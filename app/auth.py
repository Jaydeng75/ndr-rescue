"""Console login: a signed cookie that lasts 12 hours."""
import hashlib
import hmac
import time

from fastapi import HTTPException, Request

from . import config, shared

COOKIE, HOURS = "desk", 12


def sign(value: str) -> str:
    return hmac.new(config.SESSION_SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()


def check_password(user: str, password: str) -> bool:
    if not config.DESK_PASSWORD:
        return False
    same_user = hmac.compare_digest(user.encode(), config.DESK_USER.encode())
    return hmac.compare_digest(password.encode(), config.DESK_PASSWORD.encode()) and same_user


def make_cookie() -> str:
    value = str(int(time.time()) + HOURS * 3600)
    return f"{value}.{sign(value)}"


def require_desk(request: Request) -> None:
    value, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not (value.isdigit() and hmac.compare_digest(signature, sign(value)) and int(value) > time.time()):
        raise HTTPException(401, "Please sign in")


class Throttle:
    """At most `limit` calls per `seconds` for each caller. Callers are stored as a keyed hash."""

    def __init__(self, name: str, limit: int, seconds: float):
        self.name, self.limit, self.seconds = name, limit, seconds

    def check(self, who: str) -> None:
        if not shared.take(f"{self.name}:{sign(who)[:24]}", self.limit, self.seconds):
            raise HTTPException(429, "Too many requests, please wait a moment")
