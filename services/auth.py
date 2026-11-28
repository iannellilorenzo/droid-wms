from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict
from functools import wraps
from typing import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from werkzeug.security import check_password_hash

from config import SETTINGS

_FAILED_LOGINS: dict[str, list[float]] = defaultdict(list)
MAX_ATTEMPTS = 8
WINDOW_SECONDS = 300


def _sign(payload: str) -> str:
    sig = hmac.new(SETTINGS.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def create_session_token() -> str:
    exp = int(time.time()) + SETTINGS.session_max_age
    return _sign(f"admin:{exp}")


def verify_session_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    payload, _, sig = token.rpartition(".")
    expected = hmac.new(SETTINGS.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        _, exp_str = payload.split(":", 1)
        return int(exp_str) > int(time.time())
    except ValueError:
        return False


def is_authenticated(request: Request) -> bool:
    return verify_session_token(request.cookies.get(SETTINGS.session_cookie_name))


def check_rate_limit(client_ip: str) -> bool:
    now = time.time()
    recent = [t for t in _FAILED_LOGINS[client_ip] if now - t < WINDOW_SECONDS]
    _FAILED_LOGINS[client_ip] = recent
    return len(recent) < MAX_ATTEMPTS


def record_failed_login(client_ip: str) -> None:
    _FAILED_LOGINS[client_ip].append(time.time())


def clear_failed_logins(client_ip: str) -> None:
    _FAILED_LOGINS.pop(client_ip, None)


def verify_app_password(password: str) -> bool:
    return bool(password) and check_password_hash(SETTINGS.app_password_hash, password)


def verify_close_pin(pin: str) -> bool:
    return bool(pin) and check_password_hash(SETTINGS.close_pin_hash, pin)


def _passes_csrf_check(request: Request) -> bool:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    fetch_site = request.headers.get("sec-fetch-site", "").lower()
    if fetch_site and fetch_site not in ("same-origin", "same-site", "none"):
        return False
    if request.url.path.startswith("/api/"):
        return request.headers.get("x-requested-with") == "droid-wms"
    return True


def require_auth(handler: Callable):
    @wraps(handler)
    async def wrapper(request: Request, *args, **kwargs):
        if not is_authenticated(request):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"error": "Sessione scaduta"}, status_code=401)
            return RedirectResponse(url="/login", status_code=303)
        if not _passes_csrf_check(request):
            return JSONResponse({"error": "Richiesta bloccata da controllo CSRF"}, status_code=403)
        return await handler(request, *args, **kwargs)

    return wrapper
