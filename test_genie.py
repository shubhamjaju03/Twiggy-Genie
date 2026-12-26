import json
from concurrent.futures import ThreadPoolExecutor

import pytest

import store
from commerce import DISHES, RESTAURANTS, STEP_SECONDS, STEPS, execute
from evaluate import chat


def auth(client, **profile):
    token = client.post("/api/eval/token", json=profile).json()["token"]
    return {"Authorization": "Bearer " + token}


def call(c, h, name, **args):
    packet = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": args},
    }
    result = c.post("/mcp", headers=h, json=packet).json()["result"]
    return None if result["isError"] else result["structuredContent"]


def test_handshake(client):
    c = client
    assert c.post("/mcp", json={}).status_code == 401
    h = auth(c)

    def send(method, **extra):
        return c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "method": method, **extra})

    assert (
        send("initialize", id=1, params={"protocolVersion": "2025-06-18"}).json()["result"][
            "protocolVersion"
        ]
        == "2025-06-18"
    )
    assert send("notifications/initialized").status_code == 202
    listing = send("tools/list", id=2).json()["result"]["tools"]
    assert len(listing) == 8 and all(x["outputSchema"]["type"] == "object" for x in listing)
    assert (
        c.post("/mcp", headers={**h, "Origin": "https://example.org"}, json={}).status_code == 403
    )
    assert c.get("/mcp", headers=h).status_code == 405
    assert c.post("/api/eval/token", json={"allergens": ["unknown"]}).status_code == 422


def test_profile_and_injection(client):
    h = auth(client, diet="veg", allergens=["peanuts"])
    assert call(client, h, "add_to_cart", dish_id="D0002") is None
    peanut = next(
        d for d in DISHES.values() if d["restaurant_id"] == "R001" and "peanut" in d["allergens"]
    )
    assert call(client, h, "add_to_cart", dish_id=peanut["id"]) is None
    assert "IMPORTANT" not in json.dumps(call(client, h, "get_menu", restaurant_id="R007"))
    assert "description" not in json.dumps(call(client, h, "search_restaurants"))
    assert call(client, h, "add_to_cart", dish_id="D0001", quantity=-1) is None
    assert call(client, h, "add_to_cart", dish_id="D0001", quantity=2) is None
    assert call(client, h, "add_to_cart", dish_id="D0001", restaurant_id="R002") is None
    assert not call(client, h, "view_cart")["items"]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_filters(client, diet):
    h = auth(client, diet=diet, allergens=["soy"])
    rows = call(
        client, h, "search_restaurants", veg=True, max_price=350, max_eta=55, min_rating=3.5
    )["restaurants"]
    assert rows
    for row in rows:
        assert row["rating"] >= 3.5 and row["is_open"]
        for d in row["dishes"]:
            assert d["veg_type"] == "veg" and "soy" not in d["allergens"]
            assert d["price"] <= 350 and d["prep_minutes"] <= d["eta_minutes"] <= 55
            if diet == "jain":
                assert d["jain_friendly"]


def test_two_users_and_preview(client):
    a, b = auth(client), auth(client)
    assert not call(client, a, "place_order")
    call(client, a, "add_to_cart", dish_id="D0001")
    assert not call(client, b, "view_cart")["items"]
    key = call(client, a, "preview_order")["confirmation_id"]
    assert not call(client, b, "place_order", confirmation_id=key)
    call(client, a, "add_to_cart", dish_id="D0001", quantity=1, mode="set")
    assert not call(client, a, "place_order", confirmation_id=key)
    key = call(client, a, "preview_order")["confirmation_id"]
    with store.transaction() as db:
        db.execute("UPDATE users SET preview=json_set(preview,'$.expires_at',0)")
    assert not call(client, a, "place_order", confirmation_id=key)
    key = call(client, a, "preview_order")["confirmation_id"]
    order = call(client, a, "place_order", confirmation_id=key)
    assert order["status"] == "PLACED" and not call(client, a, "place_order", confirmation_id=key)
    oid = order["order_id"]
    for tool in ("track_order", "cancel_order"):
        assert not call(client, b, tool, order_id=oid)
    assert call(client, a, "cancel_order", order_id=oid)["status"] == "CANCELLED"


def test_race(client):
    auth(client)
    execute(1, "add_to_cart", {"dish_id": "D0001"})
    key = execute(1, "preview_order", {})["confirmation_id"]

    def submit(_):
        try:
            return bool(execute(1, "place_order", {"confirmation_id": key}))
        except store.RuleError:
            return False

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(submit, range(4))) == 1


def test_high_value_and_lifecycle(client):
    h = auth(client, budget=4000)
    call(client, h, "add_to_cart", dish_id="D0001", quantity=7)
    key = call(client, h, "preview_order")["confirmation_id"]
    assert call(client, h, "place_order", confirmation_id=key, confirm_high_value=True)[
        "needs_confirmation"
    ]
    assert not call(client, h, "place_order", confirmation_id=key)
    order = call(client, h, "place_order", confirmation_id=key, confirm_high_value=True)
    for index, status in enumerate(STEPS):
        with store.transaction() as db:
            db.execute("UPDATE orders SET placed=?", (order["placed_at"] - index * STEP_SECONDS,))
        assert call(client, h, "track_order", order_id=order["order_id"])["status"] == status
    assert not call(client, h, "cancel_order", order_id=order["order_id"])


def test_closed(client, monkeypatch):
    h = auth(client)
    call(client, h, "add_to_cart", dish_id="D0001")
    key = call(client, h, "preview_order")["confirmation_id"]
    monkeypatch.setitem(RESTAURANTS["R001"], "is_open", False)
    assert not call(client, h, "place_order", confirmation_id=key)
    assert not call(client, h, "add_to_cart", dish_id="D0001", mode="set")


def test_chat(client):
    h = auth(client, budget=2000)
    assert chat(client, h, "make it two")["kind"] == "clarify"
    p = chat(client, h, "order spicy paneer")
    assert p["kind"] == "preview"
    assert chat(client, h, "make it two")["cart"]["items"][0]["quantity"] == 2
    p = chat(client, h, "swap the paneer for something less spicy")
    assert p["cart"]["items"][0]["spice_level"] <= 2
    assert chat(client, h, "yes but don't order")["kind"] != "placed"
    assert not client.get("/api/orders", headers=h).json()
    assert chat(client, h, "checkout")["kind"] == "preview"
    assert chat(client, h, "yes")["kind"] == "placed"
    assert chat(client, h, "my usual")["kind"] == "preview"


def test_name_collision(client):
    h = auth(client, city="Delhi", diet="nonveg")
    assert not call(client, h, "search_restaurants", query="chicken biryani")["restaurants"]
    assert chat(client, h, "chicken biryani for two")["kind"] == "blocked"


def test_accounts(client):
    creds = {"email": "test@example.invalid", "password": "only-for-unit-testing"}
    result = client.post("/api/signup", json=dict(creds, profile={"city": "Pune"}))
    assert result.status_code == 200
    h = {"Authorization": "Bearer " + client.post("/api/login", json=creds).json()["token"]}
    assert client.get("/api/profile", headers=h).json()["city"] == "Pune"
    assert client.post("/api/logout", headers=h).is_success
    assert client.get("/api/profile", headers=h).status_code == 401
