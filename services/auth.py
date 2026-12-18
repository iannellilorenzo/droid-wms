from __future__ import annotations

import hashlib
import hmac
import os
import time
from collections import defaultdict
from functools import wraps
from typing import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from werkzeug.security import check_password_hash

from config import SETTINGS

_FAILED_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
MAX_ATTEMPTS = 8
WINDOW_SECONDS = 300
MAX_TRACKED_KEYS = 1000


def _sign(payload: str) -> str:
    sig = hmac.new(SETTINGS.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


# --- Revoca delle sessioni -------------------------------------------------------------
# Il cookie è firmato e senza stato lato server: per poterlo invalidare ogni token porta
# un "epoch". "Esci da tutti i dispositivi" incrementa l'epoch e tutti i token precedenti
# smettono di valere. I token emessi prima dell'introduzione dell'epoch valgono come epoch 0.

def current_session_epoch() -> int:
    try:
        return int(SETTINGS.session_epoch_file.read_text(encoding="ascii").strip() or 0)
    except (FileNotFoundError, ValueError):
        return 0


def revoke_all_sessions() -> int:
    new_epoch = current_session_epoch() + 1
    path = SETTINGS.session_epoch_file
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(str(new_epoch), encoding="ascii")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return new_epoch


def create_session_token(remember: bool = True) -> str:
    ttl = SETTINGS.remember_max_age if remember else 60 * 60 * 24
    exp = int(time.time()) + ttl
    return _sign(f"admin:{exp}:{current_session_epoch()}")


def verify_session_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    payload, _, sig = token.rpartition(".")
    expected = hmac.new(SETTINGS.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    parts = payload.split(":")
    if len(parts) == 2:
        parts.append("0")  # token emessi prima della v6.2.0
    if len(parts) != 3 or parts[0] != "admin":
        return False
    try:
        exp, epoch = int(parts[1]), int(parts[2])
    except ValueError:
        return False
    return exp > int(time.time()) and epoch == current_session_epoch()


def is_authenticated(request: Request) -> bool:
    return verify_session_token(request.cookies.get(SETTINGS.session_cookie_name))


# --- Limite tentativi (login e PIN) ----------------------------------------------------

def check_rate_limit(key: str) -> bool:
    now = time.time()
    recent = [t for t in _FAILED_ATTEMPTS[key] if now - t < WINDOW_SECONDS]
    if recent:
        _FAILED_ATTEMPTS[key] = recent
    else:
        _FAILED_ATTEMPTS.pop(key, None)
    if len(_FAILED_ATTEMPTS) > MAX_TRACKED_KEYS:
        for stale in [k for k, v in _FAILED_ATTEMPTS.items() if not v or now - v[-1] >= WINDOW_SECONDS]:
            _FAILED_ATTEMPTS.pop(stale, None)
    return len(recent) < MAX_ATTEMPTS


def record_failed_login(key: str) -> None:
    _FAILED_ATTEMPTS[key].append(time.time())


def clear_failed_logins(key: str) -> None:
    _FAILED_ATTEMPTS.pop(key, None)


def client_key(request: Request, scope: str = "login") -> str:
    host = request.client.host if request.client else "unknown"
    return f"{scope}:{host}"


# --- Verifica credenziali ---------------------------------------------------------------

def _verify_secret(plain: str, stored_hash: str) -> bool:
    # Solo hash salted di werkzeug: niente più confronto in chiaro o SHA-256 senza sale.
    if not plain or not stored_hash:
        return False
    if stored_hash.startswith(("pbkdf2:", "scrypt:")):
        return check_password_hash(stored_hash, plain)
    return False


def verify_app_password(password: str) -> bool:
    return _verify_secret(password, SETTINGS.app_password_hash)


def verify_close_pin(pin: str) -> bool:
    return _verify_secret(pin, SETTINGS.close_pin_hash)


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
