"""Eight typed commerce operations. All writes run inside one SQLite transaction."""

import json
import math
import os
import secrets
import time
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from store import CENTRES, Diet, RuleError, Strict, normalize, transaction, user

DATA = Path(__file__).parent / "data"


def catalogue(filename):
    with (DATA / filename).open(encoding="utf-8") as f:
        return {row["id"]: row for row in json.load(f)}


RESTAURANTS = catalogue("restaurants.json")
DISHES = catalogue("dishes.json")
# Free-text descriptions never enter a model, client or tool response.
for restaurant in RESTAURANTS.values():
    restaurant.pop("description", None)
MENUS = {rid: [] for rid in RESTAURANTS}
for dish in DISHES.values():
    MENUS[dish["restaurant_id"]].append(dish)
STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP_SECONDS = max(1, int(os.getenv("TWIGGY_STEP_SECONDS", "30")))


class Search(Strict):
    query: str = Field(default="", max_length=100)
    cuisine: str = ""
    city: str = ""
    restaurant_id: str = ""
    diet: Diet | None = None
    veg: bool = False
    allergens: list[str] = Field(default_factory=list)
    min_rating: float = Field(default=0, ge=0, le=5)
    max_price: int | None = Field(default=None, ge=1)
    max_eta: int | None = Field(default=None, ge=1)
    min_spice: int = Field(default=1, ge=1, le=5)
    max_spice: int = Field(default=5, ge=1, le=5)
    limit: int = Field(default=20, ge=1, le=50)

    _allergens = field_validator("allergens")(normalize)


class Menu(Strict):
    restaurant_id: str


class Add(Strict):
    dish_id: str
    restaurant_id: str | None = None
    quantity: int = Field(default=1, ge=0, le=50, strict=True)
    mode: Literal["add", "set"] = "add"
    replace_dish_id: str | None = None


class Place(Strict):
    confirmation_id: str = Field(min_length=1, max_length=100)
    confirm_high_value: bool = False


class Track(Strict):
    order_id: str


class Dish(Strict):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class Restaurant(Strict):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    distance_km: float
    eta_minutes: int | None
    dishes: list[Dish]


class Results(Strict):
    restaurants: list[Restaurant]


class Line(Dish):
    quantity: int


class Cart(Strict):
    restaurant: str | None
    items: list[Line]
    total: int
    budget: int
    eta_minutes: int
    requires_extra_confirmation: bool


class Preview(Cart):
    confirmation_id: str
    expires_at: float
    address: str


class Order(Cart):
    order_id: str
    status: str
    placed_at: float
    address: str


def matches(d, diet, allergens):
    if set(allergens).intersection(d["allergens"]):
        return False
    if diet == "jain":
        return d["veg_type"] == "veg" and d["jain_friendly"]
    if diet == "veg":
        return d["veg_type"] == "veg"
    if diet == "eggetarian":
        return d["veg_type"] in ("egg", "veg")
    return True


def distance(profile, r):
    origin = CENTRES[profile.city] if profile.lat is None else (profile.lat, profile.lng)
    a, b, x, y = map(math.radians, (*origin, r["lat"], r["lng"]))
    h = math.sin((x - a) / 2) ** 2 + math.cos(a) * math.cos(x) * math.sin((y - b) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def describe(d, km):
    return dict(d, eta_minutes=d["prep_minutes"] + math.ceil(km * 60 / 25))


def listing(profile, r, q):
    km = distance(profile, r)
    dishes = []
    for d in MENUS[r["id"]]:
        if not matches(d, profile.diet, profile.allergens):
            continue
        if not matches(d, q.diet, q.allergens) or (q.veg and d["veg_type"] != "veg"):
            continue
        if q.max_price is not None and d["price"] > q.max_price:
            continue
        if not q.min_spice <= d["spice_level"] <= q.max_spice:
            continue
        desc = describe(d, km)
        if q.max_eta is not None and desc["eta_minutes"] > q.max_eta:
            continue
        # Never join words across fields: a chicken dish at Biryani House
        # isn't necessarily chicken biryani.
        phrase = q.query.lower()
        if (
            all(word in d["name"].lower() for word in phrase.split())
            or phrase == d["id"].lower()
            or phrase == r["name"].lower()
            or phrase == r["cuisine"].lower()
        ):
            dishes.append(desc)
    dishes.sort(key=lambda d: (-d["rating"], d["price"], d["eta_minutes"]))
    return dict(
        id=r["id"],
        name=r["name"],
        city=r["city"],
        cuisine=r["cuisine"],
        rating=r["rating"],
        is_open=r["is_open"],
        distance_km=round(km, 2),
        eta_minutes=min((d["eta_minutes"] for d in dishes), default=None),
        dishes=dishes,
    )


def search_restaurants(db, uid, q):
    """Open restaurants near the profile address. max_eta in minutes, max_price per dish in INR. Includes up to five matching dishes per restaurant."""
    profile, _ = user(db, uid)
    results = []
    for r in RESTAURANTS.values():
        if not r["is_open"] or r["city"] != profile.city or r["rating"] < q.min_rating:
            continue
        if q.city and q.city.lower() != profile.city.lower():
            continue
        if q.restaurant_id and r["id"] != q.restaurant_id:
            continue
        if q.cuisine.lower() not in r["cuisine"].lower():
            continue
        item = listing(profile, r, q)
        if item["dishes"]:
            item["dishes"] = item["dishes"][:5]
            item["eta_minutes"] = min(d["eta_minutes"] for d in item["dishes"])
            results.append(item)
    results.sort(key=lambda r: (-r["rating"], r["eta_minutes"]))
    return {"restaurants": results[: q.limit]}


def get_menu(db, uid, q):
    """Read the restaurant menu filtered by the user's diet and allergies. Check is_open and city."""
    if q.restaurant_id not in RESTAURANTS:
        raise RuleError("Unknown restaurant.")
    return listing(user(db, uid)[0], RESTAURANTS[q.restaurant_id], Search())


def summarize(profile, cart):
    items, total, name, eta = [], 0, None, 0
    if len({DISHES[k]["restaurant_id"] for k in cart}) > 1:
        raise RuleError("One kitchen per order. Remove the other items first.")
    for key, qty in cart.items():
        d = DISHES[key]
        r = RESTAURANTS[d["restaurant_id"]]
        if not matches(d, profile.diet, profile.allergens):
            raise RuleError("This dish conflicts with your diet or allergens.")
        if not r["is_open"] or r["city"] != profile.city:
            raise RuleError("This restaurant is closed or outside your delivery city.")
        if not 1 <= qty <= 50:
            raise RuleError("Choose 1 to 50 portions.")
        line = dict(describe(d, distance(profile, r)), quantity=qty)
        items.append(line)
        name = r["name"]
        eta = max(eta, line["eta_minutes"])
        total += d["price"] * qty
    if total > profile.budget:
        raise RuleError(
            f"₹{total} exceeds your ₹{profile.budget} budget. Change the limit in Profile first."
        )
    return dict(
        restaurant=name,
        items=items,
        total=total,
        budget=profile.budget,
        eta_minutes=eta,
        requires_extra_confirmation=total > 2000,
    )


def view_cart(db, uid, q):
    """Read your current cart, total price and ETA."""
    return summarize(*user(db, uid))


def add_to_cart(db, uid, q):
    """Add portions, set an absolute quantity (zero removes), or atomically swap using replace_dish_id."""
    profile, cart = user(db, uid)
    d = DISHES.get(q.dish_id)
    if not d or (q.restaurant_id and q.restaurant_id != d["restaurant_id"]):
        raise RuleError("Dish not found at this restaurant.")
    if q.replace_dish_id:
        if not cart.pop(q.replace_dish_id, None) or not q.quantity:
            raise RuleError("Select a valid item to swap.")
    if q.quantity == 0:
        cart.pop(q.dish_id, None)
    else:
        cart[q.dish_id] = q.quantity + (cart.get(q.dish_id, 0) if q.mode == "add" else 0)
    result = summarize(profile, cart)
    db.execute("UPDATE users SET cart=?,preview=NULL WHERE id=?", (json.dumps(cart), uid))
    return result


def preview_order(db, uid, q):
    """Create a single-use five-minute confirmation. Show the entire preview and ask the user before placing."""
    profile, cart = user(db, uid)
    if not cart:
        raise RuleError("Your cart is empty.")
    result = dict(
        summarize(profile, cart),
        confirmation_id=secrets.token_urlsafe(24),
        expires_at=time.time() + 300,
        address=f"{profile.address}, {profile.city}",
    )
    db.execute("UPDATE users SET preview=? WHERE id=?", (json.dumps(result), uid))
    return result


def place_order(db, uid, q):
    """Place only after explicit user approval. Above ₹2,000 the first attempt returns a second challenge. Ask again before retrying with confirm_high_value."""
    raw = db.execute("SELECT preview FROM users WHERE id=?", (uid,)).fetchone()[0]
    preview = json.loads(raw or "{}")
    if preview.get("confirmation_id") != q.confirmation_id or preview["expires_at"] <= time.time():
        raise RuleError("Invalid or expired confirmation. Request a new preview.")
    current = view_cart(db, uid, None)
    if any(current[k] != preview[k] for k in current):
        raise RuleError("Your cart changed. Preview again.")
    if current["requires_extra_confirmation"]:
        if not preview.get("challenged"):
            preview["challenged"] = True
            db.execute("UPDATE users SET preview=? WHERE id=?", (json.dumps(preview), uid))
            return {
                "needs_confirmation": True,
                "total": current["total"],
                "message": "Above ₹2,000. Ask for a second yes to place this order.",
            }
        if not q.confirm_high_value:
            raise RuleError("Second confirmation required.")
    oid = "TG-" + secrets.token_hex(6).upper()
    current["address"] = preview["address"]
    db.execute(
        "INSERT INTO orders(id,uid,snapshot,placed) VALUES(?,?,?,?)",
        (oid, uid, json.dumps(current), time.time()),
    )
    db.execute("UPDATE users SET cart='{}',preview=NULL WHERE id=?", (uid,))
    return track_order(db, uid, Track(order_id=oid))


class Challenge(Strict):
    needs_confirmation: bool
    total: int
    message: str


class Placement(Strict):
    result: Order | Challenge


def track_order(db, uid, q):
    """Check a simulated order by its order_id."""
    row = db.execute("SELECT * FROM orders WHERE id=? AND uid=?", (q.order_id, uid)).fetchone()
    if not row:
        raise RuleError("Order not found.")
    step = max(0, min(4, int((time.time() - row["placed"]) / STEP_SECONDS)))
    return dict(
        json.loads(row["snapshot"]),
        order_id=row["id"],
        placed_at=row["placed"],
        status="CANCELLED" if row["cancelled"] else STEPS[step],
    )


def cancel_order(db, uid, q):
    """Cancel a PLACED or ACCEPTED order before the kitchen starts preparing it."""
    if track_order(db, uid, q)["status"] not in STEPS[:2]:
        raise RuleError("Cancellation window closed.")
    db.execute("UPDATE orders SET cancelled=1 WHERE id=? AND uid=?", (q.order_id, uid))
    return track_order(db, uid, q)


TOOLS = {
    fn.__name__: (fn, args, out)
    for fn, args, out in (
        (search_restaurants, Search, Results),
        (get_menu, Menu, Restaurant),
        (view_cart, Strict, Cart),
        (add_to_cart, Add, Cart),
        (preview_order, Strict, Preview),
        (place_order, Place, Placement),
        (track_order, Track, Order),
        (cancel_order, Track, Order),
    )
}
READS = {"search_restaurants", "get_menu", "view_cart", "track_order"}


def execute(uid, name, arguments):
    if name not in TOOLS:
        raise RuleError("Unknown tool.")
    fn, args, out = TOOLS[name]
    query = args.model_validate(arguments)
    with transaction(name not in READS) as db:
        result = fn(db, uid, query)
        if out is Placement:
            out = Challenge if result.get("needs_confirmation") else Order
        return out.model_validate(result).model_dump()
