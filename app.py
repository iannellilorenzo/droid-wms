from __future__ import annotations

import asyncio
import html
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config import SETTINGS
from database import DomainError, db, products_repo
from services.auth import (
    check_rate_limit,
    clear_failed_logins,
    client_key,
    create_session_token,
    is_authenticated,
    record_failed_login,
    require_auth,
    revoke_all_sessions,
    verify_app_password,
    verify_close_pin,
)
from services.catalog import normalize_ean, normalize_pim, parse_price, serialize_product
from services.csv_importer import MAX_CSV_BYTES, import_inventory_csv
from services.reports import build_daily_reports

LOGIN_HTML = """<!doctype html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Login — droid-wms</title>
  <link rel="icon" href="/static/icons/icon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/static/css/app.css?v=__VERSION__">
</head>
<body>
  <main class="login-shell">
    <section class="card">
      <h1 class="brand__title mb-12">droid-wms <span class="brand__ver">v__VERSION__</span></h1>
      __ERROR__
      <form method="post" action="/login">
        <div class="mb-8">
          <label class="field-label" for="pwd">Password</label>
          <input type="password" id="pwd" name="password" class="input" autocomplete="current-password" autofocus required>
        </div>
        <label class="row text-sm text-muted mb-12">
          <input type="checkbox" name="remember" value="1" checked>
          <span>Ricorda questo dispositivo per sempre</span>
        </label>
        <button type="submit" class="btn btn--full">Accedi</button>
      </form>
    </section>
  </main>
</body>
</html>
"""


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self'; "
            "img-src 'self' blob: data:; "
            "media-src 'self' blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self';"
        )
        return response


LOGIN_ERRORS = {
    "rate": "Troppi tentativi, attendi 5 minuti",
    "pwd": "Password errata",
}
MAX_QTY_DELTA = 999


def _price_input(raw: Any) -> float | None:
    """Prezzo digitato a mano: vuoto o N/A lo toglie, un testo illeggibile è un errore.

    Prima "abc" diventava N/A in silenzio, cancellando il prezzo esistente.
    """
    price = parse_price(raw)
    text = str(raw if raw is not None else "").strip().upper()
    if price == float("inf") or (price is None and text not in ("", "N/A", "NA", "-")):
        raise DomainError("Prezzo non valido: scrivilo come 699,00", 400)
    return price


def _optional_int(raw: Any, field: str) -> int | None:
    """Intero opzionale da JSON: None/""/0 => None, altrimenti int valido o DomainError 400."""
    if raw in (None, "", 0, "0"):
        return None
    if isinstance(raw, bool):
        raise DomainError(f"Valore non valido per {field}", 400)
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise DomainError(f"Valore non valido per {field}", 400) from exc


async def _read_json(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise DomainError("Payload JSON non valido", 400)
        return payload
    except DomainError:
        raise
    except Exception as exc:
        raise DomainError("Corpo JSON malformato", 400) from exc


async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse({"error": exc.message}, status_code=exc.status_code)


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # Il traceback completo finisce comunque in server.log (Starlette rilancia l'eccezione
    # a Uvicorn dopo aver inviato questa risposta): al client nessun dettaglio interno.
    return JSONResponse({"error": "Errore interno del server: riprova o controlla server.log"}, status_code=500)


@asynccontextmanager
async def lifespan(app: Starlette):
    await asyncio.to_thread(db.ensure_initialized)
    yield


async def page_login(request: Request) -> Response:
    if is_authenticated(request):
        return RedirectResponse(url="/", status_code=303)
    message = LOGIN_ERRORS.get(request.query_params.get("err", ""))
    banner = f'<p class="text-amber text-sm mb-8">{html.escape(message)}</p>' if message else ""
    return HTMLResponse(LOGIN_HTML.replace("__VERSION__", html.escape(SETTINGS.version)).replace("__ERROR__", banner))


async def action_login(request: Request) -> Response:
    client_ip = client_key(request, "login")
    if not check_rate_limit(client_ip):
        return RedirectResponse(url="/login?err=rate", status_code=303)

    form = await request.form()
    password = str(form.get("password") or "")
    remember = form.get("remember") == "1"
    if not verify_app_password(password):
        record_failed_login(client_ip)
        return RedirectResponse(url="/login?err=pwd", status_code=303)

    clear_failed_logins(client_ip)
    resp = RedirectResponse(url="/", status_code=303)
    # Secure quando la richiesta arriva in HTTPS (ngrok imposta X-Forwarded-Proto, che Uvicorn
    # accetta da 127.0.0.1); resta utilizzabile anche in http://127.0.0.1 sul telefono.
    cookie_kwargs = {"httponly": True, "samesite": "lax", "secure": request.url.scheme == "https"}
    if remember:
        cookie_kwargs["max_age"] = SETTINGS.remember_max_age
    resp.set_cookie(SETTINGS.session_cookie_name, create_session_token(remember=remember), **cookie_kwargs)
    return resp


async def action_logout(request: Request) -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SETTINGS.session_cookie_name)
    return resp


@require_auth
async def action_logout_all(request: Request) -> JSONResponse:
    """Invalida i cookie di tutti i dispositivi (anche questo): serve se un telefono va perso."""
    await asyncio.to_thread(revoke_all_sessions)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SETTINGS.session_cookie_name)
    return resp


async def health(request: Request) -> JSONResponse:
    """Diagnostica per watchdog: nessun dato, solo se server e database rispondono."""
    headers = {"Cache-Control": "no-store"}
    try:
        await asyncio.to_thread(db.ping)
    except Exception:  # noqa: BLE001 - qualunque errore DB = servizio non pronto
        return JSONResponse({"status": "error", "db": "error"}, status_code=503, headers=headers)
    return JSONResponse({"status": "ok", "db": "ok"}, headers=headers)


@require_auth
async def page_index(request: Request) -> Response:
    return FileResponse(
        SETTINGS.static_dir / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


async def service_worker(request: Request) -> Response:
    return FileResponse(
        SETTINGS.static_dir / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@require_auth
async def api_list_products(request: Request) -> JSONResponse:
    rows = await asyncio.to_thread(products_repo.list_all)
    return JSONResponse({"products": [serialize_product(r) for r in rows]})


@require_auth
async def api_create_product(request: Request) -> JSONResponse:
    data = await _read_json(request)
    titolo = str(data.get("titolo") or "").strip()
    if not titolo:
        raise DomainError("Il titolo è obbligatorio", 400)

    codice_mw = normalize_pim(data.get("codice_mw"))
    raw_ean = str(data.get("ean") or "").strip()
    ean = normalize_ean(raw_ean, enforce_checksum=True) if raw_ean else None
    if raw_ean and not ean:
        raise DomainError("EAN non valido (verifica 12/13 cifre e cifra di controllo)", 400)

    prezzo = _price_input(data.get("prezzo"))
    note = str(data.get("note") or "")
    try:
        giacenza = max(0, int(data.get("giacenza") or 0))
    except (TypeError, ValueError) as exc:
        raise DomainError("Giacenza non valida", 400) from exc

    row = await asyncio.to_thread(
        products_repo.create,
        codice_mw=codice_mw,
        ean=ean,
        titolo=titolo,
        prezzo=prezzo,
        giacenza=giacenza,
        note=note,
    )
    return JSONResponse(serialize_product(row), status_code=201)


@require_auth
async def api_delete_product(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    await asyncio.to_thread(products_repo.delete, pid)
    return JSONResponse({"ok": True})


@require_auth
async def api_update_qty(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    try:
        delta = int(data.get("delta") or 0)
    except (TypeError, ValueError) as exc:
        raise DomainError("Delta quantità non valido", 400) from exc
    if abs(delta) > MAX_QTY_DELTA:
        raise DomainError(f"Delta quantità fuori intervallo (max ±{MAX_QTY_DELTA})", 400)

    row, movement_id = await asyncio.to_thread(products_repo.adjust_quantity, pid, delta)
    payload = serialize_product(row)
    payload["movement_id"] = movement_id
    return JSONResponse(payload)


@require_auth
async def api_undo_movement(request: Request) -> JSONResponse:
    mid = int(request.path_params["mid"])
    row = await asyncio.to_thread(products_repo.undo_movement, mid)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_list_movements(request: Request) -> JSONResponse:
    items = await asyncio.to_thread(products_repo.list_recent_movements, 50)
    return JSONResponse({"movements": items})


@require_auth
async def api_daily_reports(request: Request) -> JSONResponse:
    sales_rows = await asyncio.to_thread(products_repo.get_today_sales_rows)
    stale = await asyncio.to_thread(products_repo.count_previous_days_movements)
    return JSONResponse(build_daily_reports(sales_rows, previous_days_movements=stale))


@require_auth
async def api_update_esposto(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    row = await asyncio.to_thread(products_repo.set_esposto, pid, bool(data.get("esposto")))
    return JSONResponse(serialize_product(row))


@require_auth
async def api_update_price(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    prezzo = _price_input(data.get("prezzo"))
    row = await asyncio.to_thread(products_repo.set_price, pid, prezzo)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_update_ean(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    ean = normalize_ean(data.get("ean"), enforce_checksum=True)
    if not ean:
        raise DomainError("EAN non valido: verifica le 12/13 cifre e la cifra di controllo", 400)

    row = await asyncio.to_thread(products_repo.set_ean, pid, ean)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_get_tavoli(request: Request) -> JSONResponse:
    items = await asyncio.to_thread(products_repo.list_tavoli)
    return JSONResponse({"tavoli": items})


@require_auth
async def api_save_tavoli(request: Request) -> JSONResponse:
    data = await _read_json(request)
    items = data.get("tavoli")
    if not isinstance(items, list):
        raise DomainError("Lista tavoli non valida", 400)
    updated = await asyncio.to_thread(products_repo.update_tavoli, items)
    return JSONResponse({"tavoli": updated})


@require_auth
async def api_update_posizione(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    tavolo = _optional_int(data.get("tavolo"), "tavolo")
    lato = str(data.get("lato") or "").strip().lower() or None
    posizione = _optional_int(data.get("posizione"), "posizione")
    resolution = str(data.get("resolution") or "check").strip().lower()
    if resolution not in ("check", "swap", "replace"):
        raise DomainError("Risoluzione conflitto non valida", 400)

    res = await asyncio.to_thread(products_repo.set_posizione, pid, tavolo, lato, posizione, resolution)
    if res.get("conflict"):
        return JSONResponse(res)
    return JSONResponse({"conflict": False, "products": [serialize_product(r) for r in res["rows"]]})


@require_auth
async def api_update_note(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await _read_json(request)
    note = str(data.get("note") or "")
    row = await asyncio.to_thread(products_repo.set_note, pid, note)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_import_csv(request: Request) -> JSONResponse:
    too_big = DomainError(f"File CSV troppo grande (max {MAX_CSV_BYTES // (1024 * 1024)} MB)", 413)
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    # margine per le intestazioni multipart; il controllo vero è sui byte letti
    if declared > MAX_CSV_BYTES + 64 * 1024:
        raise too_big

    form = await request.form()
    upload = form.get("file")
    if not upload or not hasattr(upload, "read"):
        raise DomainError("Seleziona un file CSV valido", 400)

    raw_bytes = await upload.read(MAX_CSV_BYTES + 1)
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise too_big
    summary = await asyncio.to_thread(import_inventory_csv, raw_bytes)
    return JSONResponse(
        {
            "ok": True,
            "inseriti": summary.inseriti,
            "aggiornati": summary.aggiornati,
            "saltati": summary.saltati,
            "errori": summary.errori,
            "dettagli_errori": list(summary.dettagli_errori),
        }
    )


@require_auth
async def api_list_backups(request: Request) -> JSONResponse:
    SETTINGS.backup_dir.mkdir(parents=True, exist_ok=True)
    items = []
    for path in sorted(SETTINGS.backup_dir.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size_kb": round(stat.st_size / 1024, 1),
                "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%d/%m/%Y %H:%M"),
            }
        )
    return JSONResponse({"backups": items})


@require_auth
async def api_download_backup(request: Request) -> Response:
    safe_name = Path(request.path_params["filename"]).name
    target = (SETTINGS.backup_dir / safe_name).resolve()
    if target.parent != SETTINGS.backup_dir.resolve() or not target.is_file():
        raise DomainError("Backup non trovato", 404)
    return FileResponse(target, filename=safe_name, media_type="application/octet-stream")


@require_auth
async def api_close_day(request: Request) -> JSONResponse:
    data = await _read_json(request)
    pin = str(data.get("pin") or "").strip()
    # Il PIN ha poche combinazioni: stesso limite di tentativi del login
    pin_key = client_key(request, "pin")
    if not check_rate_limit(pin_key):
        raise DomainError("Troppi tentativi con PIN errato: riprova tra qualche minuto", 429)
    if not verify_close_pin(pin):
        record_failed_login(pin_key)
        raise DomainError("PIN errato", 403)
    clear_failed_logins(pin_key)

    backup_path = await asyncio.to_thread(db.close_day_and_reset)
    return JSONResponse({"ok": True, "backup": backup_path.name})


routes = [
    Route("/login", page_login, methods=["GET"]),
    Route("/login", action_login, methods=["POST"]),
    Route("/api/logout", action_logout, methods=["POST"]),
    Route("/api/logout-all", action_logout_all, methods=["POST"]),
    Route("/health", health, methods=["GET"]),
    Route("/", page_index, methods=["GET"]),
    Route("/sw.js", service_worker, methods=["GET"]),
    Route("/api/products", api_list_products, methods=["GET"]),
    Route("/api/products", api_create_product, methods=["POST"]),
    Route("/api/products/{pid:int}", api_delete_product, methods=["DELETE"]),
    Route("/api/qty/{pid:int}", api_update_qty, methods=["POST"]),
    Route("/api/undo/{mid:int}", api_undo_movement, methods=["POST"]),
    Route("/api/movements", api_list_movements, methods=["GET"]),
    Route("/api/reports", api_daily_reports, methods=["GET"]),
    Route("/api/esposto/{pid:int}", api_update_esposto, methods=["POST"]),
    Route("/api/price/{pid:int}", api_update_price, methods=["POST"]),
    Route("/api/ean/{pid:int}", api_update_ean, methods=["POST"]),
    Route("/api/note/{pid:int}", api_update_note, methods=["POST"]),
    Route("/api/tavoli", api_get_tavoli, methods=["GET"]),
    Route("/api/tavoli", api_save_tavoli, methods=["POST"]),
    Route("/api/posizione/{pid:int}", api_update_posizione, methods=["POST"]),
    Route("/api/import-csv", api_import_csv, methods=["POST"]),
    Route("/api/backups", api_list_backups, methods=["GET"]),
    Route("/api/backups/{filename:str}", api_download_backup, methods=["GET"]),
    Route("/api/close-day", api_close_day, methods=["POST"]),
    Mount("/static", StaticFiles(directory=str(SETTINGS.static_dir)), name="static"),
]

app = Starlette(
    routes=routes,
    lifespan=lifespan,
    middleware=[Middleware(SecurityHeadersMiddleware)],
    exception_handlers={
        DomainError: handle_domain_error,
        Exception: handle_unexpected_error,
    },
)
