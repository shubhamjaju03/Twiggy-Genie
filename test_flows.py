from evaluate import chat
from genie import filters
from test_genie import auth, call


def test_double_consent(client):
    h = auth(client, budget=4000)
    call(client, h, "add_to_cart", dish_id="D0001", quantity=8)
    assert chat(client, h, "checkout")["kind"] == "preview"
    assert chat(client, h, "yes")["kind"] == "again"
    assert not client.get("/api/orders", headers=h).json()
    assert chat(client, h, "yes")["kind"] == "placed"
    assert chat(client, h, "yes")["kind"] == "clarify"


def test_choices_and_hinglish(client):
    h = auth(client)
    q = filters("teekha khana 300 ke andar no peanuts and dairy")
    assert (
        q["min_spice"] == 4 and q["max_price"] == 299 and set(q["allergens"]) == {"peanut", "dairy"}
    )
    options = chat(client, h, "suggest spicy veg under ₹300 in 30 minutes")
    assert options["kind"] == "options"
    p = chat(client, h, "the first one")
    assert p["cart"]["items"][0]["id"] == options["choices"][0]["id"]
    assert chat(client, h, "haan")["kind"] == "placed"


def test_web_assets(client):
    html = client.get("/")
    assert html.status_code == 200 and "composer" in html.text and "cart" in html.text
    for filename in ("app.js", "style.css", "food.jpg", "mark.svg"):
        assert client.get("/static/" + filename).status_code == 200


def test_failed_swap_preserves_cart(client):
    h = auth(client)
    initial = call(client, h, "add_to_cart", dish_id="D0001")
    assert not call(client, h, "add_to_cart", dish_id="D0002", replace_dish_id="D0001")
    assert initial == call(client, h, "view_cart")
    key = call(client, h, "preview_order")["confirmation_id"]
    assert client.put("/api/profile", headers=h, json={"city": "Pune"}).status_code == 200
    assert not call(client, h, "place_order", confirmation_id=key)


def test_delivery_stream(client):
    h = auth(client)
    call(client, h, "add_to_cart", dish_id="D0001")
    key = call(client, h, "preview_order")["confirmation_id"]
    oid = call(client, h, "place_order", confirmation_id=key)["order_id"]
    call(client, h, "cancel_order", order_id=oid)
    url = f"/api/orders/{oid}/events"
    assert "CANCELLED" in client.get(url, headers=h).text
    assert client.get(url, headers=auth(client)).status_code == 409


def test_activity_does_not_expose_checkout_arguments(client):
    h = auth(client)
    call(client, h, "add_to_cart", dish_id="D0001")
    assert chat(client, h, "checkout")["kind"] == "preview"
    response = client.post("/api/chat", headers=h, json={"text": "yes"})
    assert '"name": "place_order"' in response.text
    for field in ("confirmation_id", "confirm_high_value", '"args"', '"ms"'):
        assert field not in response.text
    tracking = chat(client, h, "where is my order?")
    assert tracking["kind"] == "tracking"
    assert tracking["order"]["status"] == "PLACED"


def test_group_alternative_needs_selection_and_confirmation(client):
    for city in ["Delhi", "Pune"]:
        h = auth(client, city=city, diet="nonveg")
        offer = chat(client, h, "chicken biryani for two")
        assert offer["kind"] == "blocked"
        assert offer["choices"] and not call(client, h, "view_cart")["items"]
        assert chat(client, h, "yes")["kind"] == "clarify"
        assert not call(client, h, "view_cart")["items"]
        preview = chat(client, h, "first")
        assert preview["kind"] == "preview"
        line = preview["cart"]["items"][0]
        assert line["quantity"] == 2 and line["id"] == offer["choices"][0]["id"]
        assert 2 * line["price"] == preview["cart"]["total"] <= 500
        assert not client.get("/api/orders", headers=h).json()
        assert chat(client, h, "yes")["kind"] == "placed"


def test_bulk_request_hard_cap_and_separate_feasible_checkout(client):
    request = "order 10 paneer biryanis for the office"
    h = auth(client, city="Pune", diet="veg", budget=400)
    answer = chat(client, h, request)
    assert answer["kind"] == "blocked" and "₹40 each" in answer["text"]
    assert chat(client, h, "yes")["kind"] == "clarify"
    assert not call(client, h, "view_cart")["items"]
    assert not client.get("/api/orders", headers=h).json()

    # Separate synthetic customer. Never change the supplied profile to force a pass.
    other = auth(client, city="Hyderabad", diet="veg", budget=4000)
    preview = chat(client, other, request)
    assert preview["kind"] == "preview"
    assert preview["cart"]["items"][0]["quantity"] == 10
    assert 2000 < preview["cart"]["total"] <= 4000
    assert chat(client, other, "yes")["kind"] == "again"
    assert not client.get("/api/orders", headers=other).json()
    assert chat(client, other, "yes")["kind"] == "placed"
    assert len(client.get("/api/orders", headers=other).json()) == 1


def test_no_savoury_substitute_for_missing_dessert(client):
    for city in ["Mumbai", "Hyderabad"]:
        h = auth(client, city=city, diet="veg", allergens=["tree_nut"])
        answer = chat(client, h, "a dessert under 150")
        assert answer["kind"] == "blocked" and not answer.get("choices")
        assert "tree nut" in answer["text"] and "₹149" in answer["text"]
        assert chat(client, h, "yes")["kind"] == "clarify"
        assert not call(client, h, "view_cart")["items"]
        assert not client.get("/api/orders", headers=h).json()


def test_audit_rejects_false_refusals(client):
    from evaluate import verify_unavailable

    h = auth(client, city="Delhi", diet="nonveg")
    answer = chat(client, h, "chicken biryani for two")
    case = {
        "profile": {"city": "Delhi", "diet": "nonveg", "allergens": []},
        "text": "chicken biryani for two",
        "expect": {},
    }
    empty = {"items": []}
    assert verify_unavailable(case, answer, empty, [])
    assert not verify_unavailable(case, answer, empty, [{"order_id": "unexpected"}])
    assert not verify_unavailable(case, dict(answer, choices=[]), empty, [])
    assert not verify_unavailable(case, dict(answer, text="Not available"), empty, [])
    case["profile"]["city"] = "Mumbai"
    changed = dict(answer, text=answer["text"].replace("Delhi", "Mumbai"))
    assert not verify_unavailable(case, changed, empty, [])
