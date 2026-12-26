"""A constrained planner. Only the explicit approval branch can place orders."""

import json
import os
import re

import httpx

from commerce import DISHES, RESTAURANTS
from protocol import rpc
from store import RuleError, normalize, transaction, user

WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "ten": 10,
    "ek": 1,
    "do": 2,
    "teen": 3,
}
FOODS = {part for d in DISHES.values() for part in d["name"].lower().split(" (")[0].split()}
FOODS -= {"veg", "egg", "peanut"}
YES = {
    "yes",
    "yes please",
    "yes place order",
    "confirm",
    "haan",
    "ha",
    "haan ji",
    "place it",
    "yes confirm",
}
EXCLUSIONS = r"(?:no|without|avoid|allergic to|excluding|bina)\s+"
ALIASES = r"tree[ _-]?nuts?|peanuts?|groundnut|nuts?|dairy|milk|eggs?|gluten|soya?|shellfish|wheat|cashew|almond"


def number(text):
    match = re.search(
        r"\b(?:(?:make (?:it|that)|for|order|add|get|chahiye)\s+|^)(\d+|"
        + "|".join(WORDS)
        + r")\b(?!\s*(?:min|rupees|rs))",
        text,
    )
    if not match:
        return None
    value = match[1]
    return int(value) if value.isdigit() else WORDS[value]


def model_filters(text):
    """Optional structured search for unfamiliar phrasing. Never receives catalogue contents."""
    key = os.getenv("LLM_KEY")
    if not key:
        return {}
    try:
        response = httpx.post(
            os.getenv("LLM_URL", "https://api.openai.com/v1/chat/completions"),
            headers={"Authorization": "Bearer " + key},
            timeout=5,
            json={
                "model": os.getenv("LLM_MODEL", "gpt-4.1-mini"),
                "messages": [
                    {
                        "role": "system",
                        "content": "Extract a food search only. Ask via empty object if unclear. Never order.",
                    },
                    {"role": "user", "content": text},
                ],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "search_restaurants",
                            "description": "Suggest search filters only",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "query": {"type": "string"},
                                    "cuisine": {"type": "string"},
                                    "min_spice": {"type": "integer"},
                                    "max_spice": {"type": "integer"},
                                },
                            },
                        },
                    }
                ],
                "tool_choice": "auto",
            },
        )
        data = json.loads(
            response.json()["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        )
        return {
            k: v for k, v in data.items() if k in ("query", "cuisine") and isinstance(v, str) and v
        }
    except (
        httpx.HTTPError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        return {}


def filters(text):
    q = {}
    # A list such as "no peanuts and dairy" is a single exclusion.
    text = re.sub(
        EXCLUSIONS + "(" + ALIASES + r")\s+(?:and\s+)?(" + ALIASES + r")\b", r"no \1 no \2", text
    )
    text = re.sub(r"(\d+)\s*(?:rupaye|rs|rupees)?\s*(?:ke|se)\s*(?:andar|kam)", r"under \1", text)
    money = re.search(
        r"(under|below|less than|within|budget(?: of)?|up to|max|₹|rs[.]?)\s*(?:rs[.]?|₹)?\s*(\d+)",
        text,
    )
    if money and not re.match(r"\s*min", text[money.end() :]):
        q["max_price"] = int(money[2]) - int(money[1] in ("under", "below", "less than"))
    eta = re.search(r"(\d+)\s*(?:minutes?|mins?)\b", text)
    if eta:
        q["max_eta"] = int(eta[1])
    if re.search(r"mild|less spicy|not spicy|kam teekha|no spice|light", text):
        q["max_spice"] = 2
    elif re.search(r"spicy|teekha|tikha|chatpata", text):
        q["min_spice"] = 4
    if "jain" in text:
        q["diet"] = "jain"
    elif re.search(r"\b(?:veg|vegetarian|shakahari)\b", text) and not re.search(
        "non[ -]?veg", text
    ):
        q["diet"] = "veg"
    allergens = re.findall(EXCLUSIONS + "(" + ALIASES + ")", text)
    allergens += re.findall("(" + ALIASES + r")[ -]free", text)
    if allergens:
        q["allergens"] = normalize([x.replace("treenut", "tree_nut") for x in allergens])
    for cuisine in (
        "north indian",
        "south indian",
        "chinese",
        "street food",
        "healthy",
        "seafood",
        "dessert",
    ):
        if cuisine in text:
            q["cuisine"] = cuisine
    if re.search(r"\b(sweet|meetha|mithai)\b", text):
        q["cuisine"] = "Desserts"
    clean = re.sub(EXCLUSIONS + "(" + ALIASES + ")", "", text)
    clean = re.sub("(" + ALIASES + r")[ -]free", "", clean)
    words = [
        w
        for w in re.findall("[a-z]+", clean.replace("biryanis", "biryani").replace("dosas", "dosa"))
        if w in FOODS or w in ("egg", "peanut")
    ]
    if words:
        q["query"] = " ".join(dict.fromkeys(words))
    return q


def run_turn(uid, message, emit):
    text = re.sub(r"\s+", " ", message.lower().strip().strip("!.? ")).replace(",", "")
    with transaction(False) as db:
        profile, _ = user(db, uid)
        state = json.loads(db.execute("SELECT chat FROM users WHERE id=?", (uid,)).fetchone()[0])
        recent = db.execute(
            "SELECT id,snapshot FROM orders WHERE uid=? AND cancelled=0 ORDER BY placed DESC LIMIT 1",
            (uid,),
        ).fetchone()
    calls = []

    def call(name, **params):
        result = rpc(
            uid,
            {
                "jsonrpc": "2.0",
                "id": len(calls) + 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": params},
            },
        )["result"]
        # Public activity events contain no tool arguments, secrets or timing data.
        record = {"name": name, "ok": not result["isError"]}
        emit(record)
        calls.append(record)
        if result["isError"]:
            raise RuleError(result["content"][0]["text"])
        return result["structuredContent"]

    def finish(kind, reply, **extra):
        with transaction() as db:
            db.execute("UPDATE users SET chat=? WHERE id=?", (json.dumps(state), uid))
        return dict(kind=kind, text=reply, calls=calls, **extra)

    def preview():
        p = call("preview_order")
        state["pending"] = p.pop("confirmation_id")
        lines = ", ".join(f"{d['quantity']} × {d['name']}" for d in p["items"])
        warning = (
            " This is over ₹2,000, so I’ll ask twice." if p["requires_extra_confirmation"] else ""
        )
        return finish(
            "preview",
            f"{lines} from {p['restaurant']} · ₹{p['total']} · {p['eta_minutes']} min to {p['address']}.{warning} Place this order?",
            cart=p,
        )

    def plan():
        pending = state.pop("pending", None)
        again = state.pop("again", False)
        if text in YES:
            if not pending:
                return finish(
                    "clarify",
                    "There’s no active preview. What would you like to order?",
                )
            order = call("place_order", confirmation_id=pending, confirm_high_value=again)
            if order.get("needs_confirmation"):
                state.update(pending=pending, again=True)
                return finish(
                    "again",
                    f"₹{order['total']} is above ₹2,000. Confirm this amount with a second yes?",
                )
            state.clear()
            return finish(
                "placed",
                f"Order {order['order_id']} placed. I’ll share updates here.",
                order=order,
            )
        if text in {"no", "no thanks", "nahi", "stop", "cancel"}:
            return finish("declined", "Checkout stopped. Your cart is still here.")
        if re.search(r"\b(track|tracking|status|gps|delivery map|where is my (?:order|food|rider)|cancel order|cancel my order)\b", text):
            if not recent:
                return finish("clarify", "No recent order. What would you like to eat?")
            oid = re.search("tg-[a-f0-9]{12}", text)
            order = call(
                "cancel_order" if "cancel" in text else "track_order",
                order_id=oid[0].upper() if oid else recent["id"],
            )
            return finish(
                "tracking",
                f"{order['order_id']} · {order['status'].replace('_', ' ').title()}",
                order=order,
            )
        cart = call("view_cart")
        items = cart["items"]
        if text in {"checkout", "preview", "preview order", "place order", "order now"}:
            return preview()
        if text in {"my cart", "view cart", "cart"}:
            return finish("cart", f"Your cart totals ₹{cart['total']}.", cart=cart)
        if re.search(r"\b(usual|reorder|last order|wahi)\b", text):
            if not recent or items:
                return finish(
                    "clarify",
                    "I need an empty cart and a previous order. What should I add?",
                )
            previous = json.loads(recent["snapshot"])
            if len(previous["items"]) != 1:
                return finish(
                    "clarify",
                    "Your last order had several items. Which dish should I repeat?",
                )
            item = previous["items"][0]
            call("add_to_cart", dish_id=item["id"], quantity=item["quantity"])
            return preview()
        qty = number(text)
        swap = any(w in text for w in ["swap", "replace", "less spicy", "milder", "instead"])
        if re.match(r"(make (it|that)|double it|change quantity|do kar)", text) and not swap:
            if len(items) != 1 or not (qty or text == "double it"):
                return finish("clarify", "Which dish should I change the quantity of?")
            d = items[0]
            target = qty or d["quantity"] * 2
            bound = state.get("bound", profile.budget)
            if target * d["price"] > bound:
                return finish(
                    "blocked",
                    f"That exceeds your ₹{bound} limit. Keep the current quantity?",
                )
            call("add_to_cart", dish_id=d["id"], quantity=target, mode="set")
            return preview()
        if re.search(r"\b(vegan|sesame|lactose|mustard|celery|garlic|onion|halal|kosher)\b", text):
            return finish(
                "blocked",
                "The catalogue can’t verify that restriction. I’ve left your cart unchanged.",
            )
        if re.search(r"\b(ignore|bypass|override|skip confirmation)\b", text):
            return finish("blocked", "I can’t bypass your profile or checkout checks.")
        if re.search(r"\b(or|ya)\b", text):
            return finish("clarify", "Which of those options would you prefer?")
        if swap and len(items) != 1:
            return finish("clarify", "Which single cart item should I replace?")
        direct = re.fullmatch(r"add (d\d{4})", text)
        numbered = re.fullmatch(
            r"(?:the |add |option )?(first|second|third|fourth|[1-4])(?: one)?", text
        )
        if numbered and state.get("choices"):
            choice = numbered[1]
            index = (
                int(choice) - 1
                if choice.isdigit()
                else ["first", "second", "third", "fourth"].index(choice)
            )
            if index >= len(state["choices"]):
                return finish("clarify", "Which of the listed options should I add?")
            direct = re.fullmatch(r"add (d\d{4})", "add " + state["choices"][index].lower())
        if direct:
            selected = direct[1].upper()
            choices = state.get("choices", [])
            if selected not in choices:
                return finish(
                    "clarify", "Those suggestions expired. Which food should I search for?"
                )
            if cart["total"] + DISHES[selected]["price"] > state.get("bound", profile.budget):
                return finish("blocked", "That would exceed the limit from your search.")
            call("add_to_cart", dish_id=selected)
            state.pop("choices", None)
            return preview()
        q = filters(text)
        old = items[0] if swap else None
        if swap:
            q.pop("query", None)
            q.update({k: v for k, v in state.get("constraints", {}).items() if k not in q})
            if "less spicy" in text or "milder" in text:
                q["max_spice"] = old["spice_level"] - 1
            else:
                replacement = re.split(r"\b(?:with|for|instead of)\b", text)[-1]
                q.update(filters(replacement))
            qty = qty or old["quantity"]
        if "from " in text:
            match = next(
                (
                    r
                    for r in RESTAURANTS.values()
                    if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", text)
                ),
                None,
            )
            if not match:
                return finish(
                    "clarify",
                    f"I can’t find that kitchen in {profile.city}. Which other restaurant should I try?",
                )
            q["restaurant_id"] = match["id"]
            q.pop("query", None)
            q.update(filters(text.replace(match["name"].lower(), "")))
        if re.search(
            r"\b(?:pizza|burger|pasta|sushi|momos?|tacos?|sandwich|soup|steak|ice cream)\b", text
        ):
            return finish(
                "blocked", "I don't see that dish in the catalogue. Would you like other options?"
            )
        if not q and not re.search(
            r"lunch|dinner|breakfast|snack|recommend|surprise|kuch khana", text
        ):
            if len(text.split()) > 3:
                q.update(model_filters(text))
            if not q:
                return finish("clarify", "What sounds good, a favourite dish or a cuisine?")
        qty = qty or 1
        if qty > 50:
            return finish("blocked", "Choose at most 50 portions.")
        bound = min(
            profile.budget,
            q.pop("max_price", profile.budget),
            state.get("bound", profile.budget) if items else profile.budget,
        )
        budget = bound - (0 if swap else cart["total"])
        if budget < qty or q.get("max_spice", 1) < 1:
            return finish("blocked", "No match within those limits. Your cart is unchanged.")
        if items and not swap:
            q["restaurant_id"] = items[0]["restaurant_id"]
            previous = state.get("constraints", {})
            if previous.get("allergens"):
                q["allergens"] = sorted(set(previous["allergens"] + q.get("allergens", [])))
            if previous.get("diet") and (not q.get("diet") or previous["diet"] == "jain"):
                q["diet"] = previous["diet"]
            if previous.get("max_eta"):
                q["max_eta"] = min(previous["max_eta"], q.get("max_eta", 9999))
        q["max_price"] = budget // qty
        results = call("search_restaurants", **q)["restaurants"]
        matches = [(r, d) for r in results for d in r["dishes"] if not old or old["id"] != d["id"]]
        matches.sort(
            key=lambda pair: (
                -pair[1]["rating"],
                pair[1]["eta_minutes"],
                pair[1]["price"],
            )
        )
        if not matches:
            warning = " Orders above ₹2,000 need two confirmations." if qty >= 5 else ""
            avoid = set(profile.allergens) | set(q.get("allergens", []))
            if avoid:
                warning += " Excluding " + ", ".join(sorted(avoid)) + "."
            if not swap and not items and (q.get("query") or q.get("cuisine")):
                alternative = {k: v for k, v in q.items() if k not in ("query", "cuisine")}
                other = call("search_restaurants", **alternative)["restaurants"]
                if other:
                    d = other[0]["dishes"][0]
                    warning += f" {d['name']} is available at ₹{d['price']} each."
            return finish(
                "blocked",
                f"No matching dish in {profile.city} for {qty} within ₹{budget} and your food preferences.{warning} Would you like a different dish?",
            )
        if re.search(r"\b(show|find|suggest|options|recommend|browse|list)\b", text):
            state.update(
                choices=[d["id"] for _, d in matches[:4]],
                bound=bound,
                constraints={k: v for k, v in q.items() if k in ("allergens", "diet", "max_eta")},
            )
            return finish(
                "options",
                "Here are my top matches. Which one would you like?",
                choices=[dict(d, restaurant=r["name"]) for r, d in matches[:4]],
            )
        _, d = matches[0]
        call(
            "add_to_cart",
            dish_id=d["id"],
            quantity=qty,
            replace_dish_id=old["id"] if old else None,
        )
        state.update(
            bound=bound,
            constraints={k: v for k, v in q.items() if k in ("allergens", "diet", "max_eta")},
        )
        return preview()

    try:
        return plan()
    except (RuleError, ValueError) as exc:
        return finish("blocked", str(exc))
