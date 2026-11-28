from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config import SETTINGS
from database import DB_LOCK, db
from services.auth import (
    check_rate_limit,
    clear_failed_logins,
    create_session_token,
    is_authenticated,
    record_failed_login,
    require_auth,
    verify_app_password,
    verify_close_pin,
)
from services.catalog import normalize_ean, normalize_pim, parse_price, serialize_product
from services.csv_importer import import_mediaworld_csv

LOGIN_HTML = """<!doctype html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Login — droid-wms</title>
  <link rel="stylesheet" href="/static/css/app.css?v=4.0.0">
</head>
<body>
  <main class="container" style="max-width:380px;padding-top:16vh;">
    <section class="card">
      <h1 class="brand__title mb-12">droid-wms <span class="brand__ver">v4.0.0</span></h1>
      __ERROR__
      <form method="post" action="/login">
        <div class="mb-12">
          <label class="field-label" for="pwd">Password</label>
          <input type="password" id="pwd" name="password" class="input" autofocus required>
        </div>
        <button type="submit" class="btn btn--full">Accedi</button>
      </form>
    </section>
  </main>
</body>
</html>
"""


@asynccontextmanager
async def lifespan(app: Starlette):
    db.init_schema()
    yield


async def page_login(request: Request) -> Response:
    if is_authenticated(request):
        return RedirectResponse(url="/", status_code=303)
    err = request.query_params.get("err", "")
    banner = f'<p class="text-amber text-sm mb-8">{err}</p>' if err else ""
    return HTMLResponse(LOGIN_HTML.replace("__ERROR__", banner))


async def action_login(request: Request) -> Response:
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(client_ip):
        return RedirectResponse(url="/login?err=Troppi+tentativi,+attendi+5+minuti", status_code=303)

    form = await request.form()
    password = str(form.get("password") or "")
    if not verify_app_password(password):
        record_failed_login(client_ip)
        return RedirectResponse(url="/login?err=Password+errata", status_code=303)

    clear_failed_logins(client_ip)
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(
        SETTINGS.session_cookie_name,
        create_session_token(),
        max_age=SETTINGS.session_max_age,
        httponly=True,
        samesite="lax",
    )
    return resp


async def action_logout(request: Request) -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SETTINGS.session_cookie_name)
    return resp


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
    with DB_LOCK, db.connect() as conn:
        rows = conn.execute(
            f"SELECT {db.select_cols} FROM prodotti ORDER BY esposto DESC, titolo ASC"
        ).fetchall()
    return JSONResponse({"products": [serialize_product(r) for r in rows]})


@require_auth
async def api_create_product(request: Request) -> JSONResponse:
    data = await request.json()
    titolo = str(data.get("titolo") or "").strip()
    if not titolo:
        return JSONResponse({"error": "Il titolo è obbligatorio"}, status_code=400)

    codice_mw = normalize_pim(data.get("codice_mw"))
    ean = normalize_ean(data.get("ean"))
    if ean and len(ean) not in (12, 13):
        return JSONResponse({"error": "L'EAN deve avere 12 o 13 cifre"}, status_code=400)

    prezzo = parse_price(data.get("prezzo"))
    try:
        giacenza = max(0, int(data.get("giacenza") or 0))
    except (TypeError, ValueError):
        giacenza = 0

    try:
        with DB_LOCK, db.connect() as conn:
            with conn:
                cur = conn.execute(
                    f"""
                    INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, {db.price_column}, giacenza, giacenza_base, esposto)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (codice_mw, ean, titolo, json.dumps({}), prezzo, giacenza, giacenza),
                )
                row = conn.execute(
                    f"SELECT {db.select_cols} FROM prodotti WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
        return JSONResponse(serialize_product(row), status_code=201)
    except sqlite3.IntegrityError:
        return JSONResponse({"error": "Codice PIM o EAN già presente in inventario"}, status_code=409)


@require_auth
async def api_delete_product(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    with DB_LOCK, db.connect() as conn:
        with conn:
            conn.execute("DELETE FROM prodotti WHERE id = ?", (pid,))
    return JSONResponse({"ok": True})


@require_auth
async def api_update_qty(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await request.json()
    delta = int(data.get("delta") or 0)

    with DB_LOCK, db.connect() as conn:
        with conn:
            conn.execute(
                "UPDATE prodotti SET giacenza = MAX(0, giacenza + ?), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (delta, pid),
            )
            row = conn.execute(f"SELECT {db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_update_esposto(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await request.json()
    esposto = 1 if data.get("esposto") else 0

    with DB_LOCK, db.connect() as conn:
        with conn:
            conn.execute(
                "UPDATE prodotti SET esposto = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (esposto, pid),
            )
            row = conn.execute(f"SELECT {db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_update_price(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await request.json()
    prezzo = parse_price(data.get("prezzo"))

    with DB_LOCK, db.connect() as conn:
        with conn:
            conn.execute(
                f"UPDATE prodotti SET {db.price_column} = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (prezzo, pid),
            )
            row = conn.execute(f"SELECT {db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
    return JSONResponse(serialize_product(row))


@require_auth
async def api_update_ean(request: Request) -> JSONResponse:
    pid = int(request.path_params["pid"])
    data = await request.json()
    ean = normalize_ean(data.get("ean"))
    if not ean or len(ean) not in (12, 13):
        return JSONResponse({"error": "Inserisci un codice EAN valido (12 o 13 cifre)"}, status_code=400)

    try:
        with DB_LOCK, db.connect() as conn:
            with conn:
                conn.execute(
                    "UPDATE prodotti SET ean = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (ean, pid),
                )
                row = conn.execute(f"SELECT {db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                if not row:
                    return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
        return JSONResponse(serialize_product(row))
    except sqlite3.IntegrityError:
        return JSONResponse({"error": "Questo EAN è già associato a un altro prodotto"}, status_code=409)


@require_auth
async def api_import_csv(request: Request) -> JSONResponse:
    form = await request.form()
    upload = form.get("file")
    if not upload or not hasattr(upload, "read"):
        return JSONResponse({"error": "Seleziona un file CSV valido"}, status_code=400)

    raw_bytes = await upload.read()
    try:
        summary = await asyncio.to_thread(import_mediaworld_csv, raw_bytes)
        return JSONResponse(
            {
                "ok": True,
                "inseriti": summary.inseriti,
                "aggiornati": summary.aggiornati,
                "saltati": summary.saltati,
            }
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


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
        return JSONResponse({"error": "Backup non trovato"}, status_code=404)
    return FileResponse(target, filename=safe_name, media_type="application/octet-stream")


@require_auth
async def api_close_day(request: Request) -> JSONResponse:
    data = await request.json()
    pin = str(data.get("pin") or "").strip()
    if not verify_close_pin(pin):
        return JSONResponse({"error": "PIN errato"}, status_code=403)

    try:
        backup_path = await asyncio.to_thread(db.close_day_and_reset)
        return JSONResponse({"ok": True, "backup": backup_path.name})
    except Exception as exc:
        return JSONResponse({"error": f"Errore chiusura giornata: {exc}"}, status_code=500)


routes = [
    Route("/login", page_login, methods=["GET"]),
    Route("/login", action_login, methods=["POST"]),
    Route("/api/logout", action_logout, methods=["POST"]),
    Route("/", page_index, methods=["GET"]),
    Route("/sw.js", service_worker, methods=["GET"]),
    Route("/api/products", api_list_products, methods=["GET"]),
    Route("/api/products", api_create_product, methods=["POST"]),
    Route("/api/products/{pid:int}", api_delete_product, methods=["DELETE"]),
    Route("/api/qty/{pid:int}", api_update_qty, methods=["POST"]),
    Route("/api/esposto/{pid:int}", api_update_esposto, methods=["POST"]),
    Route("/api/price/{pid:int}", api_update_price, methods=["POST"]),
    Route("/api/ean/{pid:int}", api_update_ean, methods=["POST"]),
    Route("/api/import-csv", api_import_csv, methods=["POST"]),
    Route("/api/backups", api_list_backups, methods=["GET"]),
    Route("/api/backups/{filename:str}", api_download_backup, methods=["GET"]),
    Route("/api/close-day", api_close_day, methods=["POST"]),
    Mount("/static", StaticFiles(directory=str(SETTINGS.static_dir)), name="static"),
]

app = Starlette(routes=routes, lifespan=lifespan)
