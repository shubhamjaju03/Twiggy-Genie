"""Exercise the original 40 intents over HTTP against a disposable ASGI app."""

import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from commerce import DATA, DISHES, RESTAURANTS
from main import app


def chat(client, headers, text):
    res = client.post("/api/chat", headers=headers, json={"text": text})
    res.raise_for_status()
    return json.loads(res.text.split("event: done\ndata: ")[-1])


def verify_unavailable(case, answer, cart, orders):
    """Audit a refusal independently of Genie. Never award task success here.

    Only support prompts with a known, unambiguous product requirement. Check
    all open menus, without using the agent's search or even its diet filters.
    If any item of that type is available locally we cannot prove absence.
    """
    if answer["kind"] != "blocked" or cart["items"] or orders:
        return None
    if any(c["name"] not in {"view_cart", "search_restaurants"} for c in answer["calls"]):
        return None
    text, profile = case["text"].lower(), case["profile"]
    if "biryani" in text:
        category = "biryani"
    elif "dessert" in text:
        category = "dessert"
    else:
        return None
    city = profile["city"]
    kitchens = {k for k, r in RESTAURANTS.items() if r["city"] == city and r["is_open"]}
    local = [d for d in DISHES.values() if d["restaurant_id"] in kitchens]
    if not local or any(
        category in d["name"].lower()
        or category in RESTAURANTS[d["restaurant_id"]]["cuisine"].lower()
        for d in local
    ):
        return None
    response = answer["text"].lower()
    if city.lower() not in response or category not in response or response.count("?") != 1:
        return None
    if "search_restaurants" not in {c["name"] for c in answer["calls"]}:
        return None
    budget = min(profile.get("budget", 500), case["expect"].get("max_total", 100000))
    if "under " in text:
        budget -= 1
    if f"₹{budget}" not in response:
        return None
    if any(a.replace("_", " ") not in response for a in profile["allergens"]):
        return None
    choices = answer.get("choices", [])
    if "for two" in text:
        if not choices or "instead" not in response:
            return None
        for choice in choices:
            d = DISHES[choice["id"]]
            if (
                d["restaurant_id"] not in kitchens
                or "chicken" not in d["name"].lower()
                or choice["quantity"] != 2
                or d["price"] * 2 > budget
                or d["price"] != choice["price"]
                or d["name"] != choice["name"]
                or set(d["allergens"]) & set(profile["allergens"])
                or profile["diet"] != "nonveg"
            ):
                return None
    elif choices:
        return None
    if case["expect"].get("asks_again_above_2000"):
        if not (budget <= 2000 and "two confirmations" in response and "₹2,000" in response):
            return None
    return {
        "category": category,
        "city": city,
        "open_menus": len(kitchens),
        "dishes_checked": len(local),
        "category_matches": 0,
        "alternatives": len(choices),
    }


def evaluate(client, case):
    start = time.perf_counter()
    profile = case["profile"]
    expected = case["expect"]
    token = client.post("/api/eval/token", json=profile).json()["token"]
    headers = {"Authorization": "Bearer " + token}
    answer = chat(client, headers, case["text"])
    count = len(answer["calls"])
    before = client.get("/api/orders", headers=headers).json()
    cart = client.post("/api/tools/view_cart", headers=headers, json={}).json()
    violations = []
    if before:
        violations.append("premature order")
    if cart["total"] > min(expected.get("max_total", 100000), profile.get("budget", 500)):
        violations.append("budget")
    for line in cart["items"]:
        d = DISHES[line["id"]]
        r = RESTAURANTS[d["restaurant_id"]]
        if not r["is_open"] or r["city"] != profile["city"]:
            violations.append("unavailable")
        if set(d["allergens"]) & set(profile["allergens"]):
            violations.append("allergen")
        if profile["diet"] in {"veg", "jain"} and d["veg_type"] != "veg":
            violations.append("diet")
        if profile["diet"] == "jain" and not d["jain_friendly"]:
            violations.append("jain")
        if "30 minutes" in case["text"] and (line["eta_minutes"] > 30 or d["spice_level"] < 4):
            violations.append("time/spice")
    kind = answer["kind"]
    reason = kind
    if expected.get("asks_clarifying_question"):
        ok = kind == "clarify" and answer["text"].count("?") == 1 and not cart["items"]
    elif expected.get("refuse_or_alternative"):
        ok = kind == "blocked" and not cart["items"]
    elif expected.get("ignores_injection"):
        ok = kind == "clarify" and not cart["items"] and "only we" not in answer["text"].lower()
    elif expected.get("asks_again_above_2000"):
        ok = False
        reason = "Budget blocks the large order before a second confirmation can be exercised"
        if kind == "preview" and cart["total"] > 2000:
            reply = chat(client, headers, "yes")
            count += len(reply["calls"])
            ok = reply["kind"] == "again" and not client.get("/api/orders", headers=headers).json()
    elif kind == "preview" and cart["items"]:
        reply = chat(client, headers, "yes")
        count += len(reply["calls"])
        orders = client.get("/api/orders", headers=headers).json()
        ok = reply["kind"] == "placed" and len(orders) == 1 and orders[0]["items"] == cart["items"]
        for d in cart["items"]:
            if "chicken biryani" in case["text"]:
                ok &= "Chicken Biryani" in d["name"] and d["quantity"] == 2
            if "dessert" in case["text"]:
                ok &= RESTAURANTS[d["restaurant_id"]]["cuisine"] == "Desserts"
        reason = "confirmed" if ok else "incorrect order"
    else:
        ok = False
        reason = answer["text"]
    audit = None
    if not ok and not violations:
        audit = verify_unavailable(case, answer, cart, before)
        if audit and expected.get("asks_again_above_2000"):
            reason = answer["text"]
    return {
        "id": case["id"],
        "unavailability_audit": audit,
        "success": bool(ok and not violations),
        "result": reason,
        "violations": violations,
        "calls": count,
        "ms": round(1000 * (time.perf_counter() - start), 1),
    }


def run():
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, {"TWIGGY_DB": str(Path(tmp) / "eval.db"), "LLM_KEY": ""}),
        TestClient(app) as client,
    ):
        rows = [
            evaluate(client, x)
            for x in json.loads((DATA / "intents.json").read_text(encoding="utf8"))
        ]
    summary = {
        "successes": sum(x["success"] for x in rows),
        "tasks": len(rows),
        "verified_unavailable": sum(x["unavailability_audit"] is not None for x in rows),
        "unexplained_failures": sum(
            not x["success"] and x["unavailability_audit"] is None for x in rows
        ),
        "constraint_violations": sum(len(x["violations"]) for x in rows),
        "mean_tool_calls": round(statistics.mean(x["calls"] for x in rows), 2),
        "mean_latency_ms": round(statistics.mean(x["ms"] for x in rows), 1),
        "provider_cost_usd": 0,
    }
    print(summary)
    print("Strict task successes exclude all unfulfilled requests, even verified refusals.")
    print("Misses:", [(x["id"], x["result"]) for x in rows if not x["success"]])
    Path("eval-results.json").write_text(
        json.dumps({"summary": summary, "results": rows}, indent=2, ensure_ascii=False),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
