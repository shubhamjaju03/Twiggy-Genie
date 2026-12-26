"""Stateless Python policy engine for Cloudflare. No D1 credentials live here.

The Worker supplies a single principal's data, never the session token. A caller
of this pure endpoint can compute a result on its own inputs but cannot read
or commit any production account. Only the Worker can persist a transition.
"""

import hmac
import json
from threading import BoundedSemaphore

from fastapi import HTTPException
from pydantic import Field

import store
from commerce import execute
from genie import run_turn
from protocol import rpc
from store import Login, Profile, RuleError, Signup, Strict

# Bound memory used by concurrent scrypt requests.
hash_slots = BoundedSemaphore(2)


class EngineInput(Strict):
    path: str
    body: dict
    state: dict | None = None
    orders: list[dict] = Field(default_factory=list, max_length=2)
    verifier: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}\.[0-9a-f]{128}$")


class ChatInput(Strict):
    text: str = Field(min_length=1, max_length=600)


def compute(request: EngineInput):
    path, body = request.path, request.body
    if path in ("/api/signup", "/api/login"):
        with hash_slots:
            if path == "/api/signup":
                credentials = Signup.model_validate(body)
                return {
                    "profile": credentials.profile.model_dump(),
                    "verifier": store.password_hash(credentials.password),
                }
            credentials = Login.model_validate(body)
            verifier = request.verifier or "00" * 16 + ".invalid"
            candidate = store.password_hash(credentials.password, verifier.split(".")[0])
            if not hmac.compare_digest(candidate, verifier):
                raise RuleError("Invalid email or password.")
            return {"ok": True}
    if path in ("/api/profile", "/api/eval/token"):
        return {"profile": Profile.model_validate(body).model_dump()}

    prior = request.state
    if not prior:
        raise HTTPException(400, "Missing state")
    with store.isolated() as db:
        profile = Profile.model_validate(prior["profile"])
        db.execute(
            "INSERT INTO users(id,profile,cart,preview,chat) VALUES(1,?,?,?,?)",
            (
                profile.model_dump_json(),
                json.dumps(prior["cart"]),
                json.dumps(prior["preview"]) if prior["preview"] else None,
                json.dumps(prior["chat"]),
            ),
        )
        original = {}
        for row in request.orders:
            original[row["id"]] = row["cancelled"]
            db.execute(
                "INSERT INTO orders(id,uid,snapshot,placed,cancelled) VALUES(?,1,?,?,?)",
                (row["id"], row["snapshot"], row["placed"], row["cancelled"]),
            )
        db.commit()
        if path == "/mcp":
            payload = rpc(1, body)
        elif path == "/api/chat":
            payload = run_turn(1, ChatInput.model_validate(body).text, lambda _: None)
        elif path.startswith("/api/tools/"):
            payload = execute(1, path.removeprefix("/api/tools/"), body)
        else:
            raise HTTPException(404, "Unknown operation")

        row = db.execute("SELECT * FROM users WHERE id=1").fetchone()
        state = {
            key: json.loads(row[key]) if row[key] else None
            for key in ("profile", "cart", "preview", "chat")
        }
        changed = [
            dict(order)
            for order in db.execute("SELECT id,snapshot,placed,cancelled FROM orders")
            if original.get(order["id"]) != order["cancelled"]
        ]
        return {"payload": payload, "state": state if state != prior else None, "changes": changed}
