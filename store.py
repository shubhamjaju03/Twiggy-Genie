"""Identity, sessions and the SQLite transaction boundary."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
ALLERGENS = {"dairy", "peanut", "tree_nut", "egg", "soy", "shellfish", "gluten"}
ALIASES = {
    "milk": "dairy",
    "eggs": "egg",
    "peanuts": "peanut",
    "tree_nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "soya": "soy",
    "wheat": "gluten",
    "prawn": "shellfish",
    "shrimp": "shellfish",
    "groundnut": "peanut",
}


def normalize(values):
    result = set()
    for value in values:
        key = value.lower().strip().replace("-", "_").replace(" ", "_")
        if key in ("nut", "nuts"):
            result.update(("peanut", "tree_nut"))
        elif key:
            result.add(ALIASES.get(key, key))
    if result - ALLERGENS:
        raise ValueError("Unknown allergen. Supported: " + ", ".join(sorted(ALLERGENS)))
    return sorted(result)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Strict):
    city: str = "Bengaluru"
    address: str = Field(default="City centre", min_length=1, max_length=180)
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: int = Field(default=500, ge=1, le=100000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    _canonical = field_validator("allergens")(normalize)

    @field_validator("city")
    @classmethod
    def valid_city(cls, city):
        city = {"Bangalore": "Bengaluru", "New Delhi": "Delhi"}.get(city.title(), city.title())
        if city not in CENTRES:
            raise ValueError("Choose one of the six supported cities")
        return city

    @model_validator(mode="after")
    def coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both latitude and longitude")
        return self


class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=10, max_length=128)


class Signup(Login):
    profile: Profile


class RuleError(Exception):
    pass


_scratch = ContextVar("request_db", default=None)


@contextmanager
def isolated():
    """Run one stateless operation with no shared database or persistent file."""
    connection = sqlite3.connect(":memory:")
    marker = _scratch.set(connection)
    try:
        setup()
        yield connection
    finally:
        _scratch.reset(marker)
        connection.close()


@contextmanager
def transaction(write=True):
    scratch = _scratch.get()
    db = scratch or sqlite3.connect(os.getenv("TWIGGY_DB", "twiggy.sqlite3"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        if scratch is None:
            db.close()


def setup():
    with transaction() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, email TEXT UNIQUE, password TEXT,
            profile TEXT NOT NULL, cart TEXT NOT NULL DEFAULT '{}',
            preview TEXT, chat TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions (
            digest TEXT PRIMARY KEY, uid INTEGER REFERENCES users(id), expires REAL);
        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY, uid INTEGER REFERENCES users(id), snapshot TEXT,
            placed REAL, cancelled INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS order_history ON orders(uid, placed DESC);
        """)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=2**15,
        r=8,
        p=3,
        maxmem=64 * 1024**2,
    )
    return salt + "." + key.hex()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db, uid):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires <= ?", (time.time(),))
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), uid, time.time() + 86400))
    return {"token": token}


def register(profile, credentials=None):
    email = credentials.email.lower() if credentials else None
    password = password_hash(credentials.password) if credentials else None
    with transaction() as db:
        try:
            uid = db.execute(
                "INSERT INTO users(email,password,profile) VALUES(?,?,?)",
                (email, password, profile.model_dump_json()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise RuleError("That email is already registered.")
        return issue(db, uid)


def login(credentials):
    with transaction(False) as db:
        row = db.execute(
            "SELECT id,password FROM users WHERE email=?", (credentials.email.lower(),)
        ).fetchone()
    stored = row["password"] if row else "00" * 16 + ".invalid"
    if not hmac.compare_digest(stored, password_hash(credentials.password, stored.split(".")[0])):
        raise RuleError("Invalid email or password.")
    with transaction() as db:
        return issue(db, row["id"])


def user(db, uid):
    row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return Profile.model_validate_json(row["profile"]), json.loads(row["cart"])
