import asyncio
import json
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

import store
from commerce import STEP_SECONDS, Track, execute, track_order
from engine import compute
from genie import run_turn
from protocol import VERSIONS, rpc
from store import Profile, RuleError, Strict, transaction

STATIC = Path(__file__).parent / "static"
limits = defaultdict(deque)


@asynccontextmanager
async def startup(app):
    store.setup()
    yield


app = FastAPI(title="Twiggy Commerce", lifespan=startup)
app.post("/engine", include_in_schema=False)(compute)


@app.middleware("http")
async def security(request: Request, call_next):
    path = request.url.path
    origin = request.headers.get("origin")
    if origin and origin != os.getenv("PUBLIC_ORIGIN", ""):
        try:
            same = urlsplit(origin).netloc == request.headers.get("host")
        except ValueError:
            same = False
        if not same or origin == "null":
            return Response(status_code=403)
    length = request.headers.get("content-length", "0")
    maximum = 256000 if path == "/engine" else 64000
    if not length.isdigit() or len(length) > 9 or int(length) > maximum:
        return Response(status_code=413)
    if path in {"/api/signup", "/api/login", "/api/eval/token", "/api/chat"}:
        queue = limits[request.client.host, path]
        now = time.monotonic()
        while queue and queue[0] < now - 60:
            queue.popleft()
        if len(queue) >= (15 if path in ("/api/login", "/api/signup") else 180):
            return JSONResponse({"detail": "Too many requests. Try again in a minute."}, 429)
        queue.append(now)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if path == "/":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' https://tile.openstreetmap.org; connect-src 'self' https://routing.openstreetmap.de; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
    if path.startswith(("/api", "/mcp", "/engine")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RuleError)
async def rejected(request, exc):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(ValidationError)
@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": exc.errors()[0]["msg"]}, 422)


def uid(request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        with transaction(False) as db:
            row = db.execute(
                "SELECT uid FROM sessions WHERE digest=? AND expires>?",
                (store.digest(token), time.time()),
            ).fetchone()
            if row:
                return row[0]
    raise HTTPException(401, "Sign in again.", headers={"WWW-Authenticate": "Bearer"})


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/eval/token")
def token(profile: Profile):
    return store.register(profile)


@app.post("/api/signup")
def signup(body: store.Signup):
    return store.register(body.profile, body)


@app.post("/api/login")
def login(body: store.Login):
    return store.login(body)


@app.post("/api/logout")
def logout(request: Request, owner=Depends(uid)):
    with transaction() as db:
        db.execute(
            "DELETE FROM sessions WHERE digest=?",
            (store.digest(request.headers["authorization"].split()[1]),),
        )
    return {"ok": True}


@app.get("/api/profile")
def profile(owner=Depends(uid)):
    with transaction(False) as db:
        return store.user(db, owner)[0]


@app.put("/api/profile")
def update(body: Profile, owner=Depends(uid)):
    with transaction() as db:
        db.execute(
            "UPDATE users SET profile=?,preview=NULL,cart='{}',chat='{}' WHERE id=?",
            (body.model_dump_json(), owner),
        )
    return body


@app.get("/api/orders")
def history(owner=Depends(uid)):
    with transaction(False) as db:
        return [
            track_order(db, owner, Track(order_id=r[0]))
            for r in db.execute(
                "SELECT id FROM orders WHERE uid=? ORDER BY placed DESC LIMIT 20",
                (owner,),
            )
        ]


@app.post("/api/tools/{name}")
def commerce(name: str, body: dict, owner=Depends(uid)):
    return execute(owner, name, body)


@app.post("/mcp")
async def mcp(request: Request, owner=Depends(uid)):
    if request.headers.get("mcp-protocol-version", VERSIONS[0]) not in VERSIONS:
        raise HTTPException(400, "Unsupported MCP version")
    try:
        packet = await request.json()
    except ValueError:
        return JSONResponse(
            {
                "id": None,
                "jsonrpc": "2.0",
                "error": {"code": -32700, "message": "Parse error"},
            },
            400,
        )
    result = await asyncio.to_thread(rpc, owner, packet)
    return Response(status_code=202) if result is None else result


class Message(Strict):
    text: str = Field(min_length=1, max_length=600)


def event(kind, data):
    return "event: " + kind + "\ndata: " + json.dumps(data, ensure_ascii=False) + "\n\n"


locks = [asyncio.Lock() for _ in range(64)]


@app.post("/api/chat")
async def chat(body: Message, owner=Depends(uid)):
    async def stream():
        queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def trace(data):
            loop.call_soon_threadsafe(queue.put_nowait, data)

        async with locks[owner % 64]:
            task = asyncio.create_task(asyncio.to_thread(run_turn, owner, body.text, trace))
            task.add_done_callback(lambda _: queue.put_nowait(None))
            while (record := await queue.get()) is not None:
                yield event("tool", record)
            result = await task
        for word in result["text"].split(" "):
            yield event("delta", word + " ")
            await asyncio.sleep(0.017)
        yield event("done", result)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@app.get("/api/orders/{order_id}/events")
async def events(order_id: str, owner=Depends(uid)):
    execute(owner, "track_order", {"order_id": order_id})

    async def stream():
        last = None
        while True:
            item = await asyncio.to_thread(execute, owner, "track_order", {"order_id": order_id})
            if last != item["status"]:
                yield event("order", item)
                last = item["status"]
            if last in ("CANCELLED", "DELIVERED"):
                break
            await asyncio.sleep(2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "X-Twiggy-Step-Seconds": str(STEP_SECONDS)},
    )


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
