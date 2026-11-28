import os
import re
import csv
import io
import json
import time
import hashlib
import asyncio
import getpass
import secrets
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
from itsdangerous import URLSafeTimedSerializer, BadSignature
from werkzeug.security import generate_password_hash, check_password_hash
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, FileResponse, Response

try:
    from selectolax.parser import HTMLParser
    HAS_SELECTOLAX = True
except ImportError:
    from bs4 import BeautifulSoup
    HAS_SELECTOLAX = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "inventario.db")
SEC_PATH = os.path.join(BASE_DIR, "security.json")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
os.makedirs(BACKUP_DIR, exist_ok=True)

TZ_ROME = ZoneInfo("Europe/Rome")
COOKIE_NAME = "droid_wms_session"
SESSION_MAX_AGE = 86400 * 3650  # 10 anni, rinnovato ad ogni richiesta

DB_LOCK = threading.Lock()
LOGIN_ATTEMPTS = {}
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 60

# Sessione HTTP persistente con connection pooling per scraping qrc.mw
HTTP_SESSION = requests.Session()
HTTP_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
})

# Regex pre-compilate a livello di modulo
RE_NON_DIGIT = re.compile(r"\D")
RE_CLEAN_NUM = re.compile(r"[^0-9.,]")
RE_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)")
RE_SCREEN = re.compile(r"(\d{2}(?:[.,]\d)?)")
RE_RAM = re.compile(r"\b(4|6|8|12|16|24|32|64)\b")
RE_SSD = re.compile(r"\b(64|128|256|512|1000|1024|2000|2048)\b")
RE_TB = re.compile(r"\b1\s*TB\b", re.I)
RE_TABLET = re.compile(r"\b(tablet|ipad|tab)\b")
RE_CPU_INTEL = re.compile(r"\b(intel|core\s*i[3579]|core\s*ultra|celeron|pentium|n100|n200)\b")
RE_CPU_AMD = re.compile(r"\b(amd|ryzen|athlon)\b")
RE_CPU_QCOM = re.compile(r"\b(snapdragon|qualcomm)\b")
RE_CPU_APPLE = re.compile(r"\b(apple|m1|m2|m3|m4)\b")
RE_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
RE_EAN = re.compile(r"(?:EAN|GTIN|Barcode|Codice\s*a\s*barre)\D{0,15}(\b\d{12,13}\b)", re.I)
RE_EAN13 = re.compile(r"\b\d{13}\b")
RE_MW = re.compile(r"(?:Codice\s*(?:articolo|prodotto|MW|PIM)?|Art\.?|SKU)\D{0,15}(\b\d{6}\b)", re.I)
RE_6DIGITS = re.compile(r"\b(\d{6})\b")

KNOWN_BRANDS = ("LENOVO", "SAMSUNG", "HP", "ASUS", "ACER", "MSI", "APPLE", "DELL", "LG", "SONY", "HUAWEI", "MICROSOFT")
DEDICATED_GPU_KW = ("RTX", "GTX", "NVIDIA", "GEFORCE", "RADEON RX", "ARC A", "ARC B", "QUADRO")
SELECT_PRODUCT_COLS = "id, codice_mw, ean, titolo, specifiche, giacenza, giacenza_base, esposto, note"


def load_or_init_security():
    if os.path.exists(SEC_PATH):
        with open(SEC_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        pwd_hash = data.get("pwd_hash") or data.get("pin_hash")
        close_pin_hash = data.get("close_pin_hash")
        if not close_pin_hash:
            close_pin_hash = generate_password_hash("1979", method="pbkdf2:sha256", salt_length=16)
            data["close_pin_hash"] = close_pin_hash
            with open(SEC_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.chmod(SEC_PATH, 0o600)
        return data["secret_key"], pwd_hash, close_pin_hash

    print("\n--- CONFIGURAZIONE NUOVA PASSWORD STRONG ---")
    while True:
        pwd = getpass.getpass("Incolla la nuova password (almeno 32 caratteri): ").strip()
        if len(pwd) >= 32:
            break
        print(f"Troppo corta ({len(pwd)} caratteri). Inserisci almeno 32 caratteri.")
    data = {
        "secret_key": secrets.token_hex(32),
        "pwd_hash": generate_password_hash(pwd, method="pbkdf2:sha256", salt_length=16),
        "close_pin_hash": generate_password_hash("1979", method="pbkdf2:sha256", salt_length=16),
    }
    with open(SEC_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(SEC_PATH, 0o600)
    return data["secret_key"], data["pwd_hash"], data["close_pin_hash"]


SECRET_KEY, PWD_HASH, CLOSE_PIN_HASH = load_or_init_security()
SERIALIZER = URLSafeTimedSerializer(SECRET_KEY, salt="droid-wms-auth")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA mmap_size=67108864")
    return conn


def init_db():
    with DB_LOCK, closing(get_db()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prodotti (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codice_mw TEXT UNIQUE,
                ean TEXT UNIQUE,
                titolo TEXT NOT NULL,
                specifiche TEXT NOT NULL,
                giacenza INTEGER NOT NULL DEFAULT 0,
                giacenza_base INTEGER NOT NULL DEFAULT 0,
                esposto INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                source_url TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(prodotti)").fetchall()}
        if "giacenza_base" not in cols:
            conn.execute("ALTER TABLE prodotti ADD COLUMN giacenza_base INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE prodotti SET giacenza_base = giacenza")
        if "note" not in cols:
            conn.execute("ALTER TABLE prodotti ADD COLUMN note TEXT NOT NULL DEFAULT ''")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_mw ON prodotti(codice_mw)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ean ON prodotti(ean)")
        conn.execute("PRAGMA journal_mode=WAL")


init_db()


def run_nightly_backup_and_reset(date_str=None):
    if not date_str:
        date_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d")

    daily_file = os.path.join(BACKUP_DIR, f"giacenze_{date_str}.csv")
    latest_file = os.path.join(BACKUP_DIR, "giacenze_latest.csv")

    with DB_LOCK, closing(get_db()) as conn, conn:
        rows = conn.execute(
            "SELECT codice_mw, ean, titolo, giacenza_base, giacenza, esposto, note, specifiche FROM prodotti ORDER BY esposto DESC, titolo ASC"
        ).fetchall()

        fieldnames = ["Codice PIM", "EAN", "Titolo", "Giacenza Precedente", "Variazione", "Giacenza Finale", "Esposto", "Note", "Prezzo EUR"]
        for path in (daily_file, latest_file):
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for r in rows:
                    try:
                        specs = json.loads(r["specifiche"])
                    except Exception:
                        specs = {}
                    delta = r["giacenza"] - r["giacenza_base"]
                    writer.writerow({
                        "Codice PIM": r["codice_mw"] or "",
                        "EAN": r["ean"] or "",
                        "Titolo": r["titolo"],
                        "Giacenza Precedente": r["giacenza_base"],
                        "Variazione": f"{delta:+d}" if delta != 0 else "0",
                        "Giacenza Finale": r["giacenza"],
                        "Esposto": "SI" if r["esposto"] else "NO",
                        "Note": r["note"] or "",
                        "Prezzo EUR": specs.get("Prezzo EUR") or specs.get("Prezzo") or "",
                    })

        conn.execute("DELETE FROM prodotti WHERE giacenza <= 0")
        conn.execute("UPDATE prodotti SET giacenza_base = giacenza, updated_at = CURRENT_TIMESTAMP")
    with DB_LOCK, closing(get_db()) as conn:
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")


def midnight_scheduler():
    last_run_date = None
    while True:
        now = datetime.now(TZ_ROME)
        today_str = now.strftime("%Y-%m-%d")
        if now.hour == 0 and now.minute < 5 and last_run_date != today_str:
            yesterday = now - timedelta(days=1)
            # Chiusura automatica SOLO per Sabato (5) e Domenica (6) appena conclusi
            if yesterday.weekday() in (5, 6):
                yesterday_str = yesterday.strftime("%Y-%m-%d")
                try:
                    run_nightly_backup_and_reset(yesterday_str)
                except Exception as e:
                    print(f"[BACKUP ERROR] {e}")
            last_run_date = today_str

        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
        sleep_sec = max(15.0, min((next_midnight - now).total_seconds(), 1800.0))
        time.sleep(sleep_sec)


threading.Thread(target=midnight_scheduler, daemon=True).start()


def get_session_data(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        data = SERIALIZER.loads(token, max_age=SESSION_MAX_AGE)
        return data if data.get("auth") else None
    except BadSignature:
        return None


def set_session_cookie(response, remember: bool):
    token = SERIALIZER.dumps({"auth": True, "remember": remember})
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE if remember else None,
        httponly=True,
        secure=True,
        samesite="lax",
    )


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in ("/login", "/logout", "/manifest.json", "/sw.js", "/icon.svg"):
            return await call_next(request)

        sess = get_session_data(request)
        if not sess:
            if path.startswith("/api/"):
                return JSONResponse({"error": "Non autorizzato"}, status_code=401)
            return RedirectResponse("/login", status_code=303)

        response = await call_next(request)
        if sess.get("remember"):
            set_session_cookie(response, remember=True)
        return response


def normalize_ean(val):
    if not val:
        return None
    digits = RE_NON_DIGIT.sub("", str(val).strip())
    if not digits:
        return None
    return digits.zfill(13) if len(digits) == 12 else digits


def normalize_mw(val):
    if not val:
        return None
    digits = RE_NON_DIGIT.sub("", str(val).strip())
    return digits if len(digits) == 6 else None


def extract_structured_meta(titolo, specs):
    up_title = titolo.upper()

    marchio = (specs.get("Marchio") or specs.get("Marca") or "").strip().upper()
    if not marchio:
        if up_title.startswith("SAM "):
            marchio = "SAMSUNG"
        elif up_title.startswith("LEN "):
            marchio = "LENOVO"
        else:
            for b in KNOWN_BRANDS:
                if b in up_title or up_title.startswith(b[:3] + " "):
                    marchio = b
                    break

    prezzo = None
    raw_price = specs.get("Prezzo EUR") if "Prezzo EUR" in specs else specs.get("Prezzo")
    if raw_price is not None and str(raw_price).strip() != "":
        m_price = RE_PRICE.search(str(raw_price))
        if m_price:
            prezzo = float(m_price.group(1).replace(",", "."))

    schermo = str(specs.get("Schermo pollici") or "").strip()
    ram = str(specs.get("RAM GB") or "").strip()
    ssd = str(specs.get("SSD GB") or "").strip()

    if not (schermo and ram and ssd):
        for k, v in specs.items():
            kl = k.lower()
            sv = str(v)
            if not schermo and ("schermo" in kl or "display" in kl or "pollici" in kl or "diagonale" in kl):
                m_s = RE_SCREEN.search(sv)
                if m_s:
                    schermo = m_s.group(1).replace(",", ".")
            elif not ram and ("ram" in kl or "memoria" in kl):
                m_r = RE_RAM.search(sv)
                if m_r:
                    ram = m_r.group(1)
            elif not ssd and ("ssd" in kl or "archiviazione" in kl or "capacità" in kl or "storage" in kl or "disco" in kl):
                m_d = RE_SSD.search(sv)
                if m_d:
                    ssd = m_d.group(1)
                elif RE_TB.search(sv):
                    ssd = "1024"

    gpu_raw = str(specs.get("GPU") or specs.get("Scheda grafica") or specs.get("Scheda video") or "").strip()
    gpu_check = f"{gpu_raw.upper()} {up_title}"
    gpu_tipo = "Dedicata" if any(kw in gpu_check for kw in DEDICATED_GPU_KW) else "Integrata"

    modello = (specs.get("Modello") or "").strip()
    cat_raw = f"{titolo} {specs.get('Tipologia', '')} {specs.get('Categoria', '')} {specs.get('Tipo', '')}".lower()
    categoria = "Tablet" if RE_TABLET.search(cat_raw) else "Computer"

    cpu_raw = f"{titolo} {specs.get('Processore', '')} {specs.get('CPU', '')} {specs.get('Marca processore', '')} {specs.get('Modello Processore', '')}".lower()
    if RE_CPU_INTEL.search(cpu_raw):
        cpu_brand = "Intel"
    elif RE_CPU_AMD.search(cpu_raw):
        cpu_brand = "AMD"
    elif RE_CPU_QCOM.search(cpu_raw):
        cpu_brand = "Qualcomm"
    elif RE_CPU_APPLE.search(cpu_raw):
        cpu_brand = "Apple"
    else:
        cpu_brand = ""

    return {
        "marchio": marchio or "Altro",
        "modello": modello,
        "categoria": categoria,
        "cpu_brand": cpu_brand,
        "prezzo": prezzo,
        "schermo": schermo,
        "ram": ram,
        "ssd": ssd,
        "gpu_raw": gpu_raw,
        "gpu_tipo": gpu_tipo,
    }


def serialize_product(row):
    try:
        specs = json.loads(row["specifiche"])
    except Exception:
        specs = {}
    giacenza = row["giacenza"]
    giacenza_base = row["giacenza_base"]
    titolo = row["titolo"]
    return {
        "id": row["id"],
        "codice_mw": row["codice_mw"],
        "ean": row["ean"],
        "titolo": titolo,
        "giacenza": giacenza,
        "giacenza_base": giacenza_base,
        "esposto": row["esposto"],
        "note": row["note"],
        "specs": specs,
        "delta": giacenza - giacenza_base,
        "meta": extract_structured_meta(titolo, specs),
    }


def scrape_mw(url: str):
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL non valido: deve iniziare con http:// o https://")

    resp = HTTP_SESSION.get(url, timeout=15)
    resp.raise_for_status()

    clean_html = RE_IMG_TAG.sub("", resp.text)
    specs = {}

    if HAS_SELECTOLAX:
        tree = HTMLParser(clean_html)
        tree.strip_tags(["script", "style", "svg", "noscript"])
        h1 = tree.css_first("h1")
        titolo = h1.text(separator=" ", strip=True) if h1 else "Prodotto MediaWorld"

        for tr in tree.css("tr"):
            cells = [c.text(separator=" ", strip=True) for c in tr.css("th, td")]
            if len(cells) >= 2 and cells[0] and cells[1]:
                specs[cells[0]] = cells[1]

        if not specs:
            for node in tree.css("div, dl, li"):
                children = [c for c in node.iter() if c.text(strip=True)]
                if len(children) == 2:
                    k = children[0].text(separator=" ", strip=True)
                    v = children[1].text(separator=" ", strip=True)
                    if 1 < len(k) < 60 and 0 < len(v) < 250 and k != v:
                        if not children[0].css_first("div, table") and not children[1].css_first("div, table"):
                            specs[k] = v

        full_text = tree.body.text(separator="\n", strip=True) if tree.body else ""
    else:
        soup = BeautifulSoup(clean_html, "html.parser")
        for tag in soup(["script", "style", "svg", "noscript"]):
            tag.decompose()
        h1 = soup.find("h1")
        titolo = h1.get_text(" ", strip=True) if h1 else "Prodotto MediaWorld"
        for tr in soup.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if len(cells) >= 2 and cells[0] and cells[1]:
                specs[cells[0]] = cells[1]
        full_text = soup.get_text("\n", strip=True)

    ean = ""
    ean_match = RE_EAN.search(full_text)
    if ean_match:
        ean = normalize_ean(ean_match.group(1)) or ""
    else:
        all_13 = RE_EAN13.findall(full_text)
        if all_13:
            ean = all_13[0]

    codice_mw = ""
    mw_match = RE_MW.search(full_text)
    if mw_match:
        codice_mw = mw_match.group(1)
    else:
        for line in reversed(full_text.splitlines()[-15:]):
            m6 = RE_6DIGITS.search(line)
            if m6:
                codice_mw = m6.group(1)
                break

    return {
        "titolo": titolo,
        "codice_mw": codice_mw,
        "ean": ean,
        "specifiche": specs,
        "source_url": url,
    }


def render_login(error: str = ""):
    err_html = f'<div class="err">{error}</div>' if error else ""
    return f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Accesso Gestionale</title>
<style>
  body {{ background:#000; color:#f4f4f5; font-family:system-ui,sans-serif; display:flex; align-items:center; justify-content:center; height:100vh; margin:0; }}
  .box {{ background:#111113; padding:28px; border-radius:16px; width:90%; max-width:360px; border:1px solid #27272a; }}
  h2 {{ margin:0 0 16px; text-align:center; }}
  input[type=password] {{ width:100%; box-sizing:border-box; padding:14px; font-size:16px; border-radius:10px; border:1px solid #3f3f46; background:#09090b; color:#fff; margin-bottom:14px; }}
  .remember {{ display:flex; align-items:center; gap:8px; font-size:14px; color:#a1a1aa; margin-bottom:16px; cursor:pointer; user-select:none; }}
  .remember input {{ width:18px; height:18px; accent-color:#e11d48; cursor:pointer; }}
  button {{ width:100%; padding:14px; font-size:16px; font-weight:600; border:none; border-radius:10px; background:#e11d48; color:#fff; cursor:pointer; }}
  .err {{ color:#fb7185; font-size:14px; margin-top:12px; text-align:center; }}
  .badge.target { background: rgba(16, 185, 129, 0.18) !important; color: #34d399 !important; border: 1px solid rgba(16, 185, 129, 0.5) !important; font-weight: 700; letter-spacing: .2px; }
</style>
</head>
<body>
<div class="box">
  <h2>Gestionale Reparto</h2>
  <form method="post" action="/login">
    <input type="password" name="password" placeholder="Password" autocomplete="current-password" autofocus required>
    <label class="remember">
      <input type="checkbox" name="remember" value="1" checked>
      <span>Ricorda questo dispositivo per sempre</span>
    </label>
    <button type="submit">Accedi</button>
  </form>
  {err_html}
</div>
</body>
</html>"""


HTML_SPA = r"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>droid-wms v3.3.5</title>
<meta name="theme-color" content="#000000">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.json">
<link rel="icon" type="image/svg+xml" href="/icon.svg">
<link rel="apple-touch-icon" href="/icon.svg">
<style>
  :root {
    --bg:#000000;
    --card:#111114;
    --card-elev:#18181c;
    --border:#26262a;
    --accent:#e11d48;
    --blue:#38bdf8;
    --green:#34d399;
    --amber:#fbbf24;
    --text:#f4f4f5;
    --muted:#a1a1aa;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    background:var(--bg);
    color:var(--text);
    font-family:system-ui,-apple-system,sans-serif;
    margin:0;
    padding:10px 12px 84px;
    max-width:740px;
    margin-inline:auto;
  }
  .topbar {
    display:flex;
    justify-content:space-between;
    align-items:center;
    gap:8px;
    margin-bottom:10px;
  }
  .topbar-title {
    font-size:18px;
    font-weight:700;
    letter-spacing:-0.2px;
    display:flex;
    align-items:baseline;
    gap:6px;
    white-space:nowrap;
  }
  .topbar-actions { display:flex; align-items:center; gap:6px; }
  .btn-report {
    background:rgba(56,189,248,0.14);
    border:1px solid rgba(56,189,248,0.42);
    color:var(--blue);
    border-radius:10px;
    padding:7px 11px;
    font-size:13px;
    font-weight:600;
    cursor:pointer;
    display:inline-flex;
    align-items:center;
    gap:5px;
  }
  .btn-menu {
    background:var(--card);
    border:1px solid var(--border);
    color:var(--text);
    border-radius:10px;
    width:36px;
    height:34px;
    font-size:18px;
    font-weight:700;
    cursor:pointer;
    display:inline-flex;
    align-items:center;
    justify-content:center;
    padding:0;
  }

  .kpi-bar { display:grid; grid-template-columns:repeat(2, 1fr); gap:6px; margin-bottom:8px; }
  .kpi-btn {
    background:var(--card);
    border:1px solid var(--border);
    border-radius:11px;
    padding:8px 10px;
    font-size:12px;
    color:var(--muted);
    display:flex;
    align-items:center;
    justify-content:space-between;
    cursor:pointer;
    text-align:left;
    font-weight:500;
  }
  .kpi-btn strong { color:var(--text); font-size:14px; }
  .kpi-btn.active { border-color:var(--blue); background:rgba(56,189,248,0.14); color:#bae6fd; }
  .kpi-btn.alert { border-color:rgba(245,158,11,0.42); background:rgba(245,158,11,0.08); color:var(--amber); }
  .kpi-btn.alert strong { color:var(--amber); }
  .kpi-btn.alert.active { border-color:#f59e0b; background:rgba(245,158,11,0.22); }
  .kpi-drawer { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:10px; margin-bottom:10px; }
  .kpi-drawer-hdr { display:flex; justify-content:space-between; align-items:center; font-size:11px; color:var(--muted); margin-bottom:8px; text-transform:uppercase; letter-spacing:0.4px; }
  .kpi-chips { display:flex; flex-wrap:wrap; gap:6px; }
  .kpi-chip { background:#09090b; border:1px solid var(--border); border-radius:8px; padding:6px 10px; font-size:12px; color:var(--text); cursor:pointer; display:inline-flex; align-items:center; gap:6px; }
  .kpi-chip.sub { border-style:dashed; font-size:11px; padding:5px 9px; }
  .kpi-chip.selected { border-color:var(--blue); background:rgba(56,189,248,0.18); color:#bae6fd; }

  .sticky-bar {
    position:sticky;
    top:0;
    z-index:40;
    background:rgba(0,0,0,0.92);
    backdrop-filter:blur(10px);
    -webkit-backdrop-filter:blur(10px);
    padding:6px 0 8px;
    margin-bottom:8px;
    border-bottom:1px solid #18181b;
  }
  .search-row { display:flex; gap:6px; align-items:center; }
  .search-wrap { position:relative; flex:1; }
  .search-wrap input {
    width:100%;
    padding:10px 34px 10px 12px;
    border-radius:11px;
    border:1px solid #323238;
    background:var(--card);
    color:#fff;
    font-size:14px;
    font-family:inherit;
  }
  .search-wrap input:focus { outline:none; border-color:var(--blue); }
  .search-clear {
    position:absolute;
    right:6px;
    top:50%;
    transform:translateY(-50%);
    background:transparent;
    border:none;
    color:var(--muted);
    font-size:14px;
    padding:4px 6px;
    cursor:pointer;
  }
  .btn-filter {
    background:var(--card);
    border:1px solid #323238;
    color:var(--text);
    border-radius:11px;
    padding:10px 11px;
    font-size:13px;
    font-weight:600;
    cursor:pointer;
    display:inline-flex;
    align-items:center;
    gap:5px;
    white-space:nowrap;
  }
  .btn-filter.has-active { border-color:var(--blue); color:var(--blue); background:rgba(56,189,248,0.12); }
  .filter-drawer {
    background:var(--card);
    border:1px solid var(--border);
    border-radius:12px;
    padding:10px;
    margin-top:8px;
  }

  input[type=text], input[type=url], input[type=number], input[type=password], input[type=file], select {
    width:100%; padding:10px 12px; border-radius:10px; border:1px solid #323238;
    background:#09090b; color:#fff; font-size:14px; font-family:inherit;
  }
  .row { display:flex; gap:8px; align-items:center; }
  .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .grid3 { display:grid; grid-template-columns:1fr 1fr 1fr; gap:8px; }
  button { padding:10px 14px; border-radius:10px; border:none; font-weight:600; font-size:14px; cursor:pointer; background:var(--accent); color:#fff; }
  button.sec { background:#222226; color:#e4e4e7; }
  button.qty { width:40px; height:40px; font-size:20px; padding:0; border-radius:10px; }
  label.lbl { display:block; font-size:11px; color:var(--muted); margin-bottom:3px; }

  .card {
    background:var(--card);
    border:1px solid var(--border);
    border-radius:14px;
    padding:11px 12px;
    margin-bottom:9px;
  }
  .card-head {
    display:flex;
    justify-content:space-between;
    align-items:flex-start;
    gap:8px;
    margin-bottom:6px;
  }
  .card-title { font-weight:700; font-size:14.5px; line-height:1.28; }
  .btn-note-icon {
    background:transparent;
    border:1px solid var(--border);
    color:var(--muted);
    border-radius:8px;
    padding:4px 7px;
    font-size:12px;
    line-height:1;
    cursor:pointer;
    flex-shrink:0;
  }
  .btn-note-icon.has-note { border-color:rgba(251,191,36,0.45); color:var(--amber); background:rgba(251,191,36,0.08); }
  .badges-row { display:flex; flex-wrap:wrap; gap:4px; margin-bottom:8px; }
  .badge {
    display:inline-flex;
    align-items:center;
    padding:2px 7px;
    border-radius:6px;
    font-size:11.5px;
    font-weight:600;
    background:#1e1e23;
    color:var(--muted);
  }
  .badge.mw-copy { cursor:pointer; color:#e4e4e7; border:1px solid #2e2e36; }
  .badge.mw-copy:active { border-color:var(--blue); color:var(--blue); }
  .badge.delta-pos { background:rgba(16,185,129,0.18); color:var(--green); border:1px solid #10b981; font-weight:800; }
  .badge.delta-neg { background:rgba(56,189,248,0.18); color:var(--blue); border:1px solid #0ea5e9; font-weight:800; }

  .ctrl-bar {
    display:flex;
    justify-content:space-between;
    align-items:center;
    background:#09090b;
    padding:7px 9px;
    border-radius:10px;
    gap:6px;
  }
  .toggle { padding:7px 11px; border-radius:20px; font-size:12px; font-weight:700; }
  .toggle.on { background:rgba(16,185,129,0.18); color:var(--green); border:1px solid #10b981; }
  .toggle.off { background:rgba(244,63,94,0.14); color:#fb7185; border:1px solid #e11d48; }
  .price-pill {
    padding:7px 11px;
    border-radius:20px;
    font-size:12.5px;
    font-weight:700;
    background:rgba(251,191,36,0.14);
    color:var(--amber);
    border:1px solid #f59e0b;
    white-space:nowrap;
    display:inline-flex;
    align-items:center;
  }
  .price-pill.na {
    background:#18181c;
    color:var(--muted);
    border:1px solid #323238;
  }
  .note-pill {
    margin-top:7px;
    background:rgba(251,191,36,0.09);
    border:1px solid rgba(251,191,36,0.28);
    color:#fde68a;
    border-radius:8px;
    padding:5px 9px;
    font-size:12px;
    cursor:pointer;
    display:flex;
    align-items:center;
    gap:6px;
  }
  .specs { width:100%; border-collapse:collapse; margin-top:8px; font-size:12.5px; }
  .specs td { padding:5px 4px; border-bottom:1px solid #1f1f24; vertical-align:top; }
  .specs td:first-child { color:var(--muted); width:42%; }

  .fab {
    position:fixed;
    right:18px;
    bottom:20px;
    width:54px;
    height:54px;
    border-radius:99px;
    background:var(--accent);
    color:#fff;
    font-size:28px;
    font-weight:400;
    line-height:1;
    display:flex;
    align-items:center;
    justify-content:center;
    box-shadow:0 8px 24px rgba(225,29,72,0.45);
    z-index:60;
    padding:0;
  }
  .fab:active { transform:scale(0.94); }

  .sheet-backdrop {
    display:none;
    position:fixed;
    inset:0;
    background:rgba(0,0,0,0.8);
    z-index:100;
    padding:12px;
    overflow-y:auto;
    align-items:flex-end;
    justify-content:center;
  }
  .sheet-backdrop.open { display:flex; }
  .sheet-box {
    width:100%;
    max-width:520px;
    background:var(--card-elev);
    border:1px solid #2e2e34;
    border-radius:18px;
    padding:16px;
    margin:auto;
  }
  .sheet-hdr {
    display:flex;
    justify-content:space-between;
    align-items:center;
    margin-bottom:12px;
  }
  .menu-item {
    width:100%;
    background:var(--card);
    border:1px solid var(--border);
    color:var(--text);
    border-radius:12px;
    padding:12px 14px;
    font-size:14px;
    font-weight:600;
    text-align:left;
    display:flex;
    align-items:center;
    justify-content:space-between;
    text-decoration:none;
    margin-bottom:8px;
    cursor:pointer;
  }
  .menu-item.green { border-color:rgba(52,211,153,0.4); color:var(--green); background:rgba(16,185,129,0.1); }
  .menu-item.danger { border-color:rgba(244,63,94,0.35); color:#fb7185; background:rgba(244,63,94,0.08); }

  .toast {
    position:fixed;
    bottom:84px;
    left:50%;
    transform:translateX(-50%);
    background:#1e293b;
    color:var(--blue);
    border:1px solid var(--blue);
    padding:9px 16px;
    border-radius:99px;
    font-size:13px;
    font-weight:600;
    z-index:200;
    display:none;
    white-space:nowrap;
    box-shadow:0 6px 20px rgba(0,0,0,0.7);
  }
</style>
</head>
<body>

<header class="topbar">
  <div class="topbar-title">
    <span>droid-wms</span>
    <small id="count-lbl" style="color:var(--muted);font-weight:500;font-size:13px;"></small>
  </div>
  <div class="topbar-actions">
    <button type="button" class="btn-report" onclick="openReportModal()">📋 Report</button>
    <button type="button" class="btn-menu" onclick="openSheet('menuModal')" aria-label="Menu">⋮</button>
  </div>
</header>

<div id="kpiBar" class="kpi-bar"></div>
<div id="kpiDrawer" class="kpi-drawer" style="display:none;"></div>

<div class="sticky-bar">
  <div class="search-row">
    <div class="search-wrap">
      <input type="text" id="searchInput" placeholder="Cerca MW, EAN, modello o note..." oninput="debouncedRenderList()">
      <button type="button" class="search-clear" onclick="clearSearch()" title="Pulisci">✕</button>
    </div>
    <button type="button" id="btnFilterToggle" class="btn-filter" onclick="toggleFilterPanel()">
      Filtri <span id="filterBadge"></span>
    </button>
  </div>

  <div id="filterPanel" class="filter-drawer" style="display:none;">
    <div class="grid3" style="margin-bottom:8px;">
      <div>
        <label class="lbl">Ordina per</label>
        <select id="sortSelect" onchange="renderList()">
          <option value="esposto">Esposti prima</option>
          <option value="price_asc">Prezzo: crescente</option>
          <option value="price_desc">Prezzo: decrescente</option>
          <option value="qty_desc">Giacenza: alta → bassa</option>
          <option value="qty_asc">Giacenza: bassa → alta</option>
          <option value="name_asc">Nome: A → Z</option>
        </select>
      </div>
      <div>
        <label class="lbl">Stato rapido</label>
        <select id="quickFilter" onchange="renderList()">
          <option value="all">Tutti</option>
          <option value="esposti">Solo Esposti</option>
          <option value="non_esposti">Solo Non Esposti</option>
          <option value="changed">Variazioni (+n/-n)</option>
          <option value="restock">Riassortire (≤1)</option>
        </select>
      </div>
      <div>
        <label class="lbl">Target</label>
        <select id="fTarget" onchange="renderList()">
          <option value="">Tutti</option>
          <option value="all_target">Tutti Target</option>
          <option value="lenovo">Target Lenovo</option>
          <option value="hp">Target HP</option>
          <option value="intel">Target Intel 3ª</option>
        </select>
      </div>
    </div>

    <div class="grid3">
      <div>
        <label class="lbl">Marca</label>
        <select id="fBrand" onchange="renderList()"><option value="">Tutte</option></select>
      </div>
      <div>
        <label class="lbl">Schermo</label>
        <select id="fScreen" onchange="renderList()"><option value="">Tutti</option></select>
      </div>
      <div>
        <label class="lbl">Scheda Video</label>
        <select id="fGpu" onchange="renderList()">
          <option value="">Tutte</option>
          <option value="Dedicata">Dedicata</option>
          <option value="Integrata">Integrata</option>
        </select>
      </div>
      <div>
        <label class="lbl">RAM (GB)</label>
        <select id="fRam" onchange="renderList()"><option value="">Tutte</option></select>
      </div>
      <div>
        <label class="lbl">SSD (GB)</label>
        <select id="fSsd" onchange="renderList()"><option value="">Tutti</option></select>
      </div>
      <div>
        <label class="lbl">Prezzo Max (€)</label>
        <input type="number" id="fMaxPrice" placeholder="es. 800" oninput="debouncedRenderList()">
      </div>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;">
      <button type="button" class="sec" onclick="resetFilters()" style="font-size:12px;padding:6px 10px;">Azzera filtri</button>
      <button type="button" class="sec" onclick="toggleFilterPanel()" style="font-size:12px;padding:6px 10px;">Chiudi</button>
    </div>
  </div>
</div>

<div id="productList"></div>

<button type="button" class="fab" onclick="openAddModal()" aria-label="Aggiungi prodotto">+</button>

<!-- SHEET 1: MENU PRINCIPALE (⋮) -->
<div id="menuModal" class="sheet-backdrop" onclick="if(event.target===this)closeSheet('menuModal')">
  <div class="sheet-box">
    <div class="sheet-hdr">
      <strong style="font-size:16px;">Opzioni & Strumenti</strong>
      <button type="button" onclick="closeSheet('menuModal')" style="background:transparent;color:var(--muted);padding:4px 8px;">✕</button>
    </div>

    <button type="button" id="installMenuBtn" class="menu-item green" onclick="installPwaApp()">
      <span>📲 Installa app su schermata Home</span>
      <span>→</span>
    </button>

    <a href="/api/backup/download" class="menu-item" onclick="closeSheet('menuModal')">
      <span>📥 Scarica Backup CSV</span>
      <span style="color:var(--blue);font-size:12px;">CSV</span>
    </a>

    <div class="card" style="margin-bottom:8px;background:var(--card);">
      <label class="lbl" style="margin-bottom:6px;">Importa / Aggiorna da CSV MediaWorld</label>
      <form onsubmit="importCsv(event)" class="row">
        <input type="file" id="csvFile" accept=".csv" required style="padding:7px;font-size:12px;">
        <button type="submit" class="sec" style="padding:9px 12px;font-size:13px;">Importa</button>
      </form>
    </div>

    <button type="button" class="menu-item" onclick="openCloseDayModal()">
      <span>🌙 Chiudi giornata ora</span>
      <span style="color:var(--muted);font-size:11px;">PIN richiesto</span>
    </button>

    <a href="/logout" class="menu-item danger" style="margin-bottom:0;">
      <span>🚪 Esci dall'account</span>
      <span>→</span>
    </a>
  </div>
</div>

<!-- SHEET 2: AGGIUNGI PRODOTTO (FAB +) -->
<div id="addModal" class="sheet-backdrop" onclick="if(event.target===this)closeSheet('addModal')">
  <div class="sheet-box">
    <div class="sheet-hdr">
      <strong style="font-size:16px;">Aggiungi Prodotto</strong>
      <button type="button" onclick="closeSheet('addModal')" style="background:transparent;color:var(--muted);padding:4px 8px;">✕</button>
    </div>

    <div style="margin-bottom:12px;">
      <label class="lbl">Leggi da cartellino digitale qrc.mw</label>
      <div class="row">
        <input type="url" id="fetchUrl" placeholder="Incolla link https://qrc.mw/...">
        <button type="button" class="sec" id="fetchBtn" onclick="fetchFromUrl()">Leggi</button>
      </div>
    </div>

    <form id="saveForm" onsubmit="saveProduct(event)" style="border-top:1px solid var(--border);padding-top:12px;">
      <input type="hidden" id="pSourceUrl">
      <input type="hidden" id="pSpecsJson" value="{}">
      <label class="lbl">Titolo / Modello</label>
      <input type="text" id="pTitle" placeholder="es. LENOVO IdeaPad Slim 3..." required style="margin-bottom:8px;">
      <div class="grid2" style="margin-bottom:8px;">
        <div>
          <label class="lbl">Codice MW / PIM (6 cifre)</label>
          <input type="text" id="pMw" inputmode="numeric" pattern="[0-9]{6}" placeholder="es. 593522" oninput="this.value=this.value.replace(/\D/g,'')">
        </div>
        <div>
          <label class="lbl">EAN (facoltativo)</label>
          <input type="text" id="pEan" inputmode="numeric" pattern="[0-9]{12,13}" placeholder="es. 0199276800732" oninput="this.value=this.value.replace(/\D/g,'')">
        </div>
      </div>
      <div class="grid3" style="margin-bottom:12px;">
        <div>
          <label class="lbl">Prezzo € (facolt.)</label>
          <input type="text" id="pPrice" inputmode="decimal" placeholder="N/A">
        </div>
        <div>
          <label class="lbl">Giacenza iniziale</label>
          <input type="number" id="pQty" value="1" min="0">
        </div>
        <div style="padding-top:18px;">
          <label style="font-size:12.5px;"><input type="checkbox" id="pEsposto"> Esposto</label>
        </div>
      </div>
      <button type="submit" style="width:100%;">Salva prodotto</button>
    </form>
  </div>
</div>

<!-- SHEET 3: REPORT VENDUTO TARGET ITALIA -->
<div id="reportModal" class="sheet-backdrop" onclick="if(event.target===this)closeSheet('reportModal')">
  <div class="sheet-box">
    <div class="sheet-hdr">
      <strong style="font-size:16px;">Esporta Report Venduto</strong>
      <button type="button" onclick="closeSheet('reportModal')" style="background:transparent;color:var(--muted);padding:4px 8px;">✕</button>
    </div>

    <div style="font-size:11px;color:var(--muted);margin-bottom:6px;text-transform:uppercase;letter-spacing:0.4px;">
      Seleziona Marchio / CPU (copia automatica):
    </div>
    <div id="reportBrandChips" class="kpi-chips" style="margin-bottom:12px;"></div>

    <div class="grid2" style="margin-bottom:8px;">
      <div>
        <label class="lbl">Nome promoter</label>
        <input id="repPromoter" type="text" oninput="refreshReportPreview()">
      </div>
      <div>
        <label class="lbl">Orario attività</label>
        <input id="repHours" type="text" oninput="refreshReportPreview()">
      </div>
    </div>

    <div style="display:grid;grid-template-columns:2fr 1fr;gap:8px;margin-bottom:10px;">
      <div>
        <label class="lbl">Punto Vendita</label>
        <input id="repStore" type="text" oninput="refreshReportPreview()">
      </div>
      <div>
        <label class="lbl">Data (GG/MM/AA)</label>
        <input id="repDate" type="text" oninput="refreshReportPreview()">
      </div>
    </div>

    <label class="lbl">Anteprima report copiato</label>
    <textarea id="repPreview" rows="10" readonly style="width:100%;background:#09090b;color:var(--text);border:1px solid var(--border);border-radius:10px;padding:8px;font-family:monospace;font-size:12px;margin-bottom:10px;"></textarea>

    <button type="button" onclick="copyReportManual()" style="width:100%;background:#0284c7;color:#fff;border-radius:10px;padding:11px;font-weight:600;font-size:13.5px;">
      📋 Copia di nuovo negli appunti
    </button>
  </div>
</div>

<!-- SHEET 4: CONFERMA CHIUSURA GIORNATA CON PIN -->
<div id="closeDayModal" class="sheet-backdrop" onclick="if(event.target===this)closeSheet('closeDayModal')">
  <div class="sheet-box" style="max-width:380px;">
    <div class="sheet-hdr">
      <strong style="font-size:16px;">Conferma Chiusura Giornata</strong>
      <button type="button" onclick="closeSheet('closeDayModal')" style="background:transparent;color:var(--muted);padding:4px 8px;">✕</button>
    </div>
    <p style="font-size:13px;color:var(--muted);margin:0 0 12px;line-height:1.4;">
      Salva il backup CSV, elimina i prodotti a giacenza 0 e azzera tutti i contatori <strong style="color:var(--text)">+n / -n</strong>.
    </p>
    <form onsubmit="submitCloseDay(event)">
      <label class="lbl">Inserisci PIN di sicurezza</label>
      <input type="password" id="closeDayPin" inputmode="numeric" pattern="[0-9]*" placeholder="••••" required style="font-size:18px;letter-spacing:4px;text-align:center;margin-bottom:12px;">
      <button type="submit" id="closeDayBtn" style="width:100%;">Conferma & Chiudi giornata</button>
    </form>
  </div>
</div>

<!-- SHEET 5: SCANNER / MODIFICA EAN DA CARTELLINO MW -->
<div id="eanScanModal" class="sheet-backdrop" onclick="if(event.target===this)closeEanModal()">
  <div class="sheet-box" style="max-width:420px;">
    <div class="sheet-hdr">
      <strong style="font-size:16px;">Codice a barre EAN</strong>
      <button type="button" onclick="closeEanModal()" style="background:transparent;color:var(--muted);padding:4px 8px;">✕</button>
    </div>
    <div id="eanProductLabel" style="font-size:12.5px;color:var(--muted);margin-bottom:10px;line-height:1.3;"></div>

    <div id="eanCameraBox" style="position:relative;width:100%;height:200px;background:#09090b;border:1px solid var(--border);border-radius:12px;overflow:hidden;margin-bottom:10px;display:none;">
      <video id="eanVideo" playsinline webkit-playsinline autoplay muted style="width:100%;height:100%;object-fit:cover;"></video>
      <div style="position:absolute;inset:28% 12%;border:2px solid var(--blue);border-radius:10px;box-shadow:0 0 0 9999px rgba(0,0,0,0.45);pointer-events:none;"></div>
      <div style="position:absolute;bottom:8px;left:0;right:0;text-align:center;font-size:11.5px;color:#e4e4e7;text-shadow:0 1px 3px #000;">Inquadra il codice a barre del cartellino MW</div>
    </div>
    <div id="eanScanStatus" style="font-size:12px;color:var(--amber);margin-bottom:8px;display:none;"></div>
    <div style="margin-bottom:10px;">
      <input type="file" id="eanPhotoInput" accept="image/*" capture="environment" style="display:none;" onchange="handleEanPhotoFile(event)">
      <button type="button" class="btn-sec" style="width:100%;font-size:12.5px;" onclick="document.getElementById('eanPhotoInput').click()">📸 Scatta foto al cartellino (fallback Safari/Firefox)</button>
    </div>

    <form onsubmit="submitManualEan(event)">
      <label class="lbl">Codice EAN (12 o 13 cifre)</label>
      <div class="row" style="gap:8px;margin-bottom:10px;">
        <input type="text" id="eanManualInput" inputmode="numeric" pattern="[0-9]{12,13}" placeholder="es. 0199276800732" oninput="this.value=this.value.replace(/\D/g,'')">
        <button type="submit" style="white-space:nowrap;">Salva EAN</button>
      </div>
    </form>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
let PRODUCTS = [];
let KPI_TAB = null;
let KPI_SUBFILTER = null;
let REPORT_FILTER = 'Lenovo';
let _searchTimer = null;
let _deferredInstallPrompt = null;

let _levBuf0 = new Int32Array(64);
let _levBuf1 = new Int32Array(64);

const PEN_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>';

const SORTERS = {
  esposto:    (a, b) => (b.esposto - a.esposto) || a.titolo.localeCompare(b.titolo),
  price_asc:  (a, b) => (a.meta.prezzo ?? 999999) - (b.meta.prezzo ?? 999999),
  price_desc: (a, b) => (b.meta.prezzo ?? -1) - (a.meta.prezzo ?? -1),
  qty_desc:   (a, b) => b.giacenza - a.giacenza,
  qty_asc:    (a, b) => a.giacenza - b.giacenza,
  name_asc:   (a, b) => a.titolo.localeCompare(b.titolo),
};

function openSheet(id) {
  document.getElementById(id).classList.add('open');
}

function closeSheet(id) {
  document.getElementById(id).classList.remove('open');
}

function openAddModal() {
  openSheet('addModal');
  setTimeout(() => {
    const inp = document.getElementById('fetchUrl');
    if (inp) inp.focus();
  }, 60);
}

function openCloseDayModal() {
  closeSheet('menuModal');
  const inp = document.getElementById('closeDayPin');
  if (inp) inp.value = '';
  openSheet('closeDayModal');
  setTimeout(() => { if (inp) inp.focus(); }, 60);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.sheet-backdrop.open').forEach(el => el.classList.remove('open'));
  }
});

function toggleFilterPanel() {
  const panel = document.getElementById('filterPanel');
  panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
}

function updateFilterBadge() {
  let activeCount = 0;
  if (document.getElementById('sortSelect').value !== 'esposto') activeCount++;
  if (document.getElementById('quickFilter').value !== 'all') activeCount++;
  ['fTarget', 'fBrand', 'fScreen', 'fGpu', 'fRam', 'fSsd', 'fMaxPrice'].forEach(id => {
    if (document.getElementById(id).value !== '') activeCount++;
  });
  const btn = document.getElementById('btnFilterToggle');
  const badge = document.getElementById('filterBadge');
  if (activeCount > 0) {
    btn.classList.add('has-active');
    badge.textContent = `(${activeCount})`;
  } else {
    btn.classList.remove('has-active');
    badge.textContent = '';
  }
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.display = 'block';
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { t.style.display = 'none'; }, 2600);
}

async function copyTextToClipboard(text, fallbackEl = null) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (e) {}
  try {
    const ta = fallbackEl || document.createElement('textarea');
    if (!fallbackEl) {
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
    }
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, ta.value.length);
    const ok = document.execCommand('copy');
    if (!fallbackEl) document.body.removeChild(ta);
    return ok;
  } catch (e) {
    return false;
  }
}

async function apiFetch(url, opts = {}) {
  try {
    const res = await fetch(url, opts);
    if (res.status === 401) {
      location.href = '/login';
      return { ok: false, status: 401, data: {} };
    }
    if (res.status === 304) {
      return { ok: true, status: 304, notModified: true, data: null };
    }
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch (e) {}
    if (!res.ok && !data.error) {
      data.error = `Errore server (HTTP ${res.status})`;
    }
    return { ok: res.ok, status: res.status, notModified: false, data };
  } catch (e) {
    return { ok: false, status: 0, notModified: false, data: { error: 'Connessione assente o instabile' } };
  }
}

function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}

function levenshtein(a, b) {
  const alen = a.length;
  const blen = b.length;
  if (a === b) return 0;
  if (!alen) return blen;
  if (!blen) return alen;
  if (blen + 1 > _levBuf0.length) {
    _levBuf0 = new Int32Array(blen + 16);
    _levBuf1 = new Int32Array(blen + 16);
  }
  const v0 = _levBuf0;
  const v1 = _levBuf1;
  for (let j = 0; j <= blen; j++) v0[j] = j;
  for (let i = 0; i < alen; i++) {
    v1[0] = i + 1;
    const ai = a.charCodeAt(i);
    for (let j = 0; j < blen; j++) {
      const cost = ai === b.charCodeAt(j) ? 0 : 1;
      const del = v0[j + 1] + 1;
      const ins = v1[j] + 1;
      const sub = v0[j] + cost;
      v1[j + 1] = del < ins ? (del < sub ? del : sub) : (ins < sub ? ins : sub);
    }
    for (let j = 0; j <= blen; j++) v0[j] = v1[j];
  }
  return v1[blen];
}

function tokenizeSmart(str) {
  return String(str || '')
    .toLowerCase()
    .replace(/([a-zà-ÿ])(\d)/gi, '$1 $2')
    .replace(/(\d)([a-zà-ÿ])/gi, '$1 $2')
    .split(/[^a-z0-9à-ÿ]+/)
    .filter(Boolean);
}

function prepareSearchIndex(p) {
  p.meta.marchio = p.meta.marchio || 'Altro';
  p.meta.categoria = p.meta.categoria || 'Computer';
  p.meta.cpu_brand = p.meta.cpu_brand || '';
  p._modelWords = tokenizeSmart(`${p.meta.marchio} ${p.meta.modello || ''} ${p.titolo}`);
  p._noteWords = tokenizeSmart(p.note || '');
  p._allWords = [...p._modelWords, ...p._noteWords];
  p._modelSet = new Set(p._modelWords);
  p._noteSet = new Set(p._noteWords);
  return p;
}

function scoreProductSearch(p, rawQ) {
  const q = rawQ.trim().toLowerCase();
  if (!q) return 1;

  if (/^[\d\s-]+$/.test(q)) {
    const digits = q.replace(/\D/g, '');
    if (!digits) return 0;
    const ean13 = digits.length === 12 ? '0' + digits : digits;
    if (p.codice_mw && p.codice_mw.includes(digits)) return 100;
    if (p.ean && (p.ean.includes(digits) || p.ean.includes(ean13))) return 100;
    return p._allWords.includes(digits) ? 60 : 0;
  }

  const qTokens = tokenizeSmart(q);
  if (!qTokens.length) return 1;

  const modelWords = p._modelWords;
  const allWords = p._allWords;
  const modelSet = p._modelSet;
  const noteSet = p._noteSet;

  let totalScore = 0;

  for (const qt of qTokens) {
    if (/^\d+$/.test(qt)) {
      if (modelSet.has(qt)) {
        totalScore += 15;
      } else if (noteSet.has(qt)) {
        totalScore += 6;
      } else {
        return 0;
      }
      continue;
    }

    const maxDist = qt.length >= 7 ? 2 : (qt.length >= 4 ? 1 : 0);
    let bestTokenScore = 0;

    for (let idx = 0; idx < allWords.length; idx++) {
      const w = allWords[idx];
      if (/^\d+$/.test(w)) continue;
      const inModel = idx < modelWords.length;
      const weight = inModel ? 1.0 : 0.5;

      if (w === qt) {
        bestTokenScore = Math.max(bestTokenScore, 12 * weight);
        break;
      }
      if (w.startsWith(qt) && qt.length >= 2) {
        bestTokenScore = Math.max(bestTokenScore, 9 * weight);
        continue;
      }
      if (maxDist > 0 && Math.abs(w.length - qt.length) <= maxDist) {
        const dist = levenshtein(qt, w);
        if (dist <= maxDist) {
          bestTokenScore = Math.max(bestTokenScore, (8 - dist * 2) * weight);
        }
      }
    }

    if (bestTokenScore === 0) return 0;
    totalScore += bestTokenScore;
  }

  return totalScore;
}

async function loadProducts() {
  const { ok, notModified, data } = await apiFetch('/api/products');
  if (notModified) return;
  if (!ok || !Array.isArray(data)) {
    if (data && data.error) showToast(data.error);
    return;
  }
  PRODUCTS = data.map(prepareSearchIndex);
  populateFilterDropdowns();
  renderList();
}

function populateFilterDropdowns() {
  const brands = new Set(), screens = new Set(), rams = new Set(), ssds = new Set();
  for (const p of PRODUCTS) {
    if (p.meta.marchio) brands.add(p.meta.marchio);
    if (p.meta.schermo) screens.add(p.meta.schermo);
    if (p.meta.ram) rams.add(p.meta.ram);
    if (p.meta.ssd) ssds.add(p.meta.ssd);
  }

  fillSelect('fBrand', [...brands].sort(), 'Tutte');
  fillSelect('fScreen', [...screens].sort((a,b) => parseFloat(a)-parseFloat(b)), 'Tutti', v => v + '"');
  fillSelect('fRam', [...rams].sort((a,b) => parseInt(a)-parseInt(b)), 'Tutte', v => v + ' GB');
  fillSelect('fSsd', [...ssds].sort((a,b) => parseInt(a)-parseInt(b)), 'Tutti', v => v + ' GB');
}

function fillSelect(id, items, defaultLabel, fmt = v => v) {
  const sel = document.getElementById(id);
  const curr = sel.value;
  sel.innerHTML = `<option value="">${defaultLabel}</option>` +
    items.map(v => `<option value="${esc(v)}">${esc(fmt(v))}</option>`).join('');
  if (items.includes(curr)) sel.value = curr;
}

function clearSearch() {
  const inp = document.getElementById('searchInput');
  inp.value = '';
  inp.focus();
  renderList();
}

function resetFilters() {
  ['fTarget','fBrand','fScreen','fGpu','fRam','fSsd','fMaxPrice'].forEach(id => document.getElementById(id).value = '');
  document.getElementById('quickFilter').value = 'all';
  document.getElementById('sortSelect').value = 'esposto';
  KPI_TAB = null;
  KPI_SUBFILTER = null;
  renderList();
}

function toggleKpiTab(tab) {
  if (KPI_TAB === tab) {
    KPI_TAB = null;
    KPI_SUBFILTER = null;
  } else {
    KPI_TAB = tab;
    KPI_SUBFILTER = null;
  }
  renderList();
}

function clearKpiFilter() {
  KPI_TAB = null;
  KPI_SUBFILTER = null;
  renderList();
}

function applyKpiSubfilter(mode, brand, categoria, cpu) {
  const same = KPI_SUBFILTER
    && KPI_SUBFILTER.mode === mode
    && KPI_SUBFILTER.brand === brand
    && KPI_SUBFILTER.categoria === categoria
    && KPI_SUBFILTER.cpu === cpu;
  KPI_SUBFILTER = same ? null : { mode, brand, categoria, cpu };
  renderList();
}

function toggleRestockFilter() {
  const sel = document.getElementById('quickFilter');
  sel.value = sel.value === 'restock' ? 'all' : 'restock';
  renderList();
}

function renderKpiUI() {
  let totEsposti = 0, totPezzi = 0, totDelta = 0, totRestock = 0;
  const byBrand = {};
  let intelDelta = 0;

  for (const p of PRODUCTS) {
    const brand = p.meta.marchio;
    const cat = p.meta.categoria;
    if (!byBrand[brand]) {
      byBrand[brand] = {
        esposti: 0, pezzi: 0, delta: 0,
        cats: {
          Computer: { esposti: 0, pezzi: 0, delta: 0, count: 0 },
          Tablet: { esposti: 0, pezzi: 0, delta: 0, count: 0 }
        }
      };
    }
    const b = byBrand[brand];
    b.pezzi += p.giacenza;
    b.delta += p.delta;
    if (p.esposto) {
      totEsposti++;
      b.esposti++;
      if (p.giacenza <= 1) totRestock++;
    }
    if (b.cats[cat]) {
      b.cats[cat].count++;
      b.cats[cat].pezzi += p.giacenza;
      b.cats[cat].delta += p.delta;
      if (p.esposto) b.cats[cat].esposti++;
    }
    if (p.meta.cpu_brand === 'Intel') {
      intelDelta += p.delta;
    }
    totPezzi += p.giacenza;
    totDelta += p.delta;
  }

  const deltaColor = totDelta > 0 ? '#34d399' : (totDelta < 0 ? '#38bdf8' : 'var(--text)');
  const deltaStr = totDelta > 0 ? `+${totDelta}` : `${totDelta}`;
  const isRestockActive = document.getElementById('quickFilter').value === 'restock';

  document.getElementById('kpiBar').innerHTML = `
    <button type="button" class="kpi-btn ${KPI_TAB === 'esposti' ? 'active' : ''}" onclick="toggleKpiTab('esposti')">
      <span>Esposti ▾</span><strong>${totEsposti}</strong>
    </button>
    <button type="button" class="kpi-btn ${KPI_TAB === 'pezzi' ? 'active' : ''}" onclick="toggleKpiTab('pezzi')">
      <span>Pezzi totali ▾</span><strong>${totPezzi}</strong>
    </button>
    <button type="button" class="kpi-btn ${KPI_TAB === 'variazioni' ? 'active' : ''}" onclick="toggleKpiTab('variazioni')">
      <span>Variazioni oggi ▾</span><strong style="color:${deltaColor}">${deltaStr}</strong>
    </button>
    <button type="button" class="kpi-btn alert ${isRestockActive ? 'active' : ''}" onclick="toggleRestockFilter()">
      <span>Da riassortire:</span><strong>${totRestock}</strong>
    </button>
  `;

  const drawer = document.getElementById('kpiDrawer');
  if (!KPI_TAB) {
    drawer.style.display = 'none';
    return;
  }

  drawer.style.display = 'block';
  const brands = Object.keys(byBrand).sort((a, b) => byBrand[b].pezzi - byBrand[a].pezzi);
  let chipsHtml = '';
  let titleText = '';

  switch (KPI_TAB) {
    case 'esposti':
    case 'pezzi': {
      const field = KPI_TAB;
      titleText = KPI_TAB === 'esposti' ? 'Esposti per Marca & Tipologia' : 'Pezzi totali per Marca & Tipologia';
      for (const br of brands) {
        const info = byBrand[br];
        const selBrand = KPI_SUBFILTER && KPI_SUBFILTER.mode === KPI_TAB && KPI_SUBFILTER.brand === br && !KPI_SUBFILTER.categoria;
        chipsHtml += `<button type="button" class="kpi-chip ${selBrand ? 'selected' : ''}" onclick="applyKpiSubfilter('${KPI_TAB}', '${esc(br)}', null, null)">${esc(br)}: <strong>${info[field]}</strong></button>`;

        if (info.cats.Computer.count > 0 && info.cats.Tablet.count > 0) {
          const selComp = KPI_SUBFILTER && KPI_SUBFILTER.mode === KPI_TAB && KPI_SUBFILTER.brand === br && KPI_SUBFILTER.categoria === 'Computer';
          const selTab = KPI_SUBFILTER && KPI_SUBFILTER.mode === KPI_TAB && KPI_SUBFILTER.brand === br && KPI_SUBFILTER.categoria === 'Tablet';
          chipsHtml += `<button type="button" class="kpi-chip sub ${selComp ? 'selected' : ''}" onclick="applyKpiSubfilter('${KPI_TAB}', '${esc(br)}', 'Computer', null)">↳ ${esc(br)} Computer: <strong>${info.cats.Computer[field]}</strong></button>`;
          chipsHtml += `<button type="button" class="kpi-chip sub ${selTab ? 'selected' : ''}" onclick="applyKpiSubfilter('${KPI_TAB}', '${esc(br)}', 'Tablet', null)">↳ ${esc(br)} Tablet: <strong>${info.cats.Tablet[field]}</strong></button>`;
        }
      }
      break;
    }
    case 'variazioni': {
      titleText = 'Variazioni oggi (Intel / Marche)';
      const fmtD = d => d > 0 ? `+${d}` : `${d}`;
      const colD = d => d > 0 ? '#34d399' : (d < 0 ? '#38bdf8' : 'var(--muted)');

      const selIntel = KPI_SUBFILTER && KPI_SUBFILTER.mode === 'variazioni' && KPI_SUBFILTER.cpu === 'Intel';
      chipsHtml += `<button type="button" class="kpi-chip ${selIntel ? 'selected' : ''}" onclick="applyKpiSubfilter('variazioni', null, null, 'Intel')">Intel: <strong style="color:${colD(intelDelta)}">${fmtD(intelDelta)}</strong></button>`;

      for (const br of brands) {
        const info = byBrand[br];
        const selBrand = KPI_SUBFILTER && KPI_SUBFILTER.mode === 'variazioni' && KPI_SUBFILTER.brand === br && !KPI_SUBFILTER.categoria;
        chipsHtml += `<button type="button" class="kpi-chip ${selBrand ? 'selected' : ''}" onclick="applyKpiSubfilter('variazioni', '${esc(br)}', null, null)">${esc(br)}: <strong style="color:${colD(info.delta)}">${fmtD(info.delta)}</strong></button>`;

        if (info.cats.Computer.count > 0 && info.cats.Tablet.count > 0) {
          const selComp = KPI_SUBFILTER && KPI_SUBFILTER.mode === 'variazioni' && KPI_SUBFILTER.brand === br && KPI_SUBFILTER.categoria === 'Computer';
          const selTab = KPI_SUBFILTER && KPI_SUBFILTER.mode === 'variazioni' && KPI_SUBFILTER.brand === br && KPI_SUBFILTER.categoria === 'Tablet';
          chipsHtml += `<button type="button" class="kpi-chip sub ${selComp ? 'selected' : ''}" onclick="applyKpiSubfilter('variazioni', '${esc(br)}', 'Computer', null)">↳ ${esc(br)} Computer: <strong style="color:${colD(info.cats.Computer.delta)}">${fmtD(info.cats.Computer.delta)}</strong></button>`;
          chipsHtml += `<button type="button" class="kpi-chip sub ${selTab ? 'selected' : ''}" onclick="applyKpiSubfilter('variazioni', '${esc(br)}', 'Tablet', null)">↳ ${esc(br)} Tablet: <strong style="color:${colD(info.cats.Tablet.delta)}">${fmtD(info.cats.Tablet.delta)}</strong></button>`;
        }
      }
      break;
    }
  }

  drawer.innerHTML = `
    <div class="kpi-drawer-hdr">
      <span>${titleText}</span>
      <button type="button" onclick="clearKpiFilter()" style="background:transparent;color:#fb7185;padding:0;font-size:11px;">Chiudi ✕</button>
    </div>
    <div class="kpi-chips">${chipsHtml}</div>
  `;
}

function renderCard(p) {
  let deltaBadge = '';
  if (p.delta > 0) deltaBadge = `<span class="badge delta-pos">+${p.delta}</span>`;
  else if (p.delta < 0) deltaBadge = `<span class="badge delta-neg">${p.delta}</span>`;

  const specsRows = Object.entries(p.specs || {})
    .map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('');

  const hasPrice = p.meta.prezzo !== null && p.meta.prezzo !== undefined;
  const priceLabel = hasPrice
    ? `€ ${Number.isInteger(p.meta.prezzo) ? p.meta.prezzo : p.meta.prezzo.toFixed(2)}`
    : 'N/A';
  const pricePill = `<span class="price-pill ${hasPrice ? '' : 'na'}">${priceLabel}<button type="button" data-action="price" title="Modifica prezzo" style="background:transparent;border:none;color:var(--muted);padding:2px 4px;margin-left:5px;cursor:pointer;display:inline-flex;align-items:center;">${PEN_SVG}</button></span>`;

  const hasNote = Boolean(p.note && p.note.trim());
  const notePillHtml = hasNote
    ? `<div class="note-pill" data-action="note-toggle" title="Tocca per modificare nota"><span>📝</span><span>${esc(p.note)}</span></div>`
    : '';

  return `
  <div class="card" id="card-${p.id}" data-id="${p.id}">
    <div class="card-head">
      <div class="card-title">${esc(p.titolo)}</div>
      <button type="button" class="btn-note-icon ${hasNote ? 'has-note' : ''}" data-action="note-toggle" title="Note reparto">📝</button>
    </div>

    <div class="badges-row">
      ${deltaBadge}
      ${p.codice_mw ? `<span class="badge mw-copy" data-action="copy-mw" data-mw="${esc(p.codice_mw)}" title="Tocca per copiare">MW: ${esc(p.codice_mw)}</span>` : ''}
      ${p.ean ? `<span class="badge mw-copy" data-action="scan-ean" title="Tocca per modificare o scansionare EAN">EAN: ${esc(p.ean)}</span>` : `<button type="button" class="badge" data-action="scan-ean" style="background:rgba(56,189,248,0.14);color:var(--blue);border:1px solid rgba(56,189,248,0.45);cursor:pointer;">📷 +EAN</button>`}
          ${(() => { const tf = getTargetFlags(p); let b = ""; if (tf.lenovo) b += '<span class="badge target" style="background:rgba(16,185,129,0.22);color:#34d399;border:1px solid rgba(16,185,129,0.6);font-weight:700;">TARGET LENOVO</span>'; if (tf.hp) b += '<span class="badge target" style="background:rgba(16,185,129,0.22);color:#34d399;border:1px solid rgba(16,185,129,0.6);font-weight:700;">TARGET HP</span>'; if (tf.intel) b += '<span class="badge target" style="background:rgba(16,185,129,0.22);color:#34d399;border:1px solid rgba(16,185,129,0.6);font-weight:700;">TARGET INTEL 3ª</span>'; return b; })()}
      ${p.meta.ram ? `<span class="badge">${esc(p.meta.ram)}GB</span>` : ''}
      ${p.meta.ssd ? `<span class="badge">${esc(p.meta.ssd)}GB</span>` : ''}
      ${p.meta.gpu_tipo === 'Dedicata' ? `<span class="badge" style="color:#c084fc;">GPU Ded.</span>` : ''}
    </div>

    <div class="ctrl-bar">
      <div class="row" style="gap:6px;">
        <button type="button" class="sec qty" data-action="qty-dec">-</button>
        <div style="min-width:48px; text-align:center;">
          <div style="font-size:9px;color:var(--muted);letter-spacing:0.4px;">GIACENZA</div>
          <strong style="font-size:19px;">${p.giacenza}</strong>
        </div>
        <button type="button" class="sec qty" data-action="qty-inc">+</button>
      </div>

      <div class="row" style="gap:6px; flex-wrap:wrap; justify-content:flex-end;">
        ${pricePill}
        <button type="button" class="toggle ${p.esposto ? 'on' : 'off'}" data-action="esposto">
          ${p.esposto ? 'ESPOSTO: SÌ' : 'ESPOSTO: NO'}
        </button>
      </div>
    </div>

    ${notePillHtml}

    <div id="note-box-${p.id}" style="display:none; margin-top:8px;">
      <div class="row" style="gap:6px;">
        <input type="text" id="note-${p.id}" data-action="note-input" value="${esc(p.note || '')}" placeholder="Nota reparto (es. ultimo esposto, manca scatola...)" style="font-size:13px; padding:8px 10px;">
        <button type="button" class="sec" data-action="note-save" style="padding:8px 11px; font-size:12px;">Salva</button>
      </div>
    </div>

    <details style="margin-top:8px;">
      <summary style="cursor:pointer; color:var(--muted); font-size:11.5px;">Scheda tecnica (${Object.keys(p.specs || {}).length} voci) & Opzioni</summary>
      ${specsRows ? `<table class="specs">${specsRows}</table>` : ''}
      <div class="row" style="margin-top:10px;">
        <input type="url" id="enrich-${p.id}" placeholder="Integra scheda da link https://qrc.mw/..." style="padding:8px; font-size:12px;">
        <button type="button" class="sec" data-action="enrich" style="padding:8px 10px; font-size:12px;">Aggiorna</button>
      </div>
      <div style="text-align:right; margin-top:6px;">
        <button type="button" data-action="delete" style="background:transparent; color:#fb7185; font-size:12px; padding:4px;">Elimina scheda</button>
      </div>
    </details>
  </div>`;
}

function debouncedRenderList() {
  clearTimeout(_searchTimer);
  _searchTimer = setTimeout(renderList, 65);
}

function updateSingleCard(id) {
  renderKpiUI();
  updateFilterBadge();
  const activeFilter = document.getElementById('quickFilter').value;
  if (activeFilter !== 'all' || KPI_SUBFILTER) {
    renderList();
    return;
  }
  const p = PRODUCTS.find(x => x.id === id);
  const el = document.getElementById(`card-${id}`);
  if (!p || !el) {
    renderList();
    return;
  }
  const wasDetailsOpen = Boolean(el.querySelector('details')?.open);
  const noteBox = document.getElementById(`note-box-${id}`);
  const wasNoteOpen = Boolean(noteBox && noteBox.style.display !== 'none');
  const draftNote = document.getElementById(`note-${id}`)?.value;

  el.outerHTML = renderCard(p);

  const newEl = document.getElementById(`card-${id}`);
  if (newEl) {
    if (wasDetailsOpen) {
      const det = newEl.querySelector('details');
      if (det) det.open = true;
    }
    if (wasNoteOpen) {
      const nb = document.getElementById(`note-box-${id}`);
      const ni = document.getElementById(`note-${id}`);
      if (nb) nb.style.display = 'block';
      if (ni && draftNote !== undefined) ni.value = draftNote;
    }
  }
}

const TARGET_LENOVO_TABLETS = [
  '418737', '198155121869', 'zaeg0015it', 'tb520fu',
  '416146', '198153749089', 'zae40020se', 'tb373fu',
  '548160', '198158756044', 'zag60259se', 'tb710fu'
];

function getTargetFlags(p) {
  const brand = (p.meta.marchio || '').toUpperCase();
  const cat = p.meta.categoria || 'Computer';
  const specsText = Object.values(p.specs || {}).join(' ');
  const fullText = `${p.titolo || ''} ${p.meta.modello || ''} ${specsText}`;
  const low = fullText.toLowerCase();

  let isLenovoTarget = false;
  if (brand === 'LENOVO') {
    if (cat === 'Computer') {
      const isYoga = /\b(?:yoga|yslim\w*)\b/i.test(fullText);
      const isSlim5 = /(?:ideapad\s*slim\s*5|ip\s*slim\s*5|ipslim5\w*|ip5[a-z0-9]*|slim\s*5)\b/i.test(fullText);
      const isGaming = /\b(?:loq|loqess\w*|legion)\b/i.test(fullText);
      isLenovoTarget = isYoga || isSlim5 || isGaming;
    } else if (cat === 'Tablet') {
      const mw = String(p.codice_mw || '').trim();
      const ean = String(p.ean || '').trim();
      isLenovoTarget = TARGET_LENOVO_TABLETS.some(t => {
        const needle = String(t).toLowerCase().trim();
        return (mw && mw === needle) || (ean && ean === needle) || low.includes(needle);
      });
    }
  }

  let isHpTarget = false;
  if (brand === 'HP') {
    isHpTarget = /\bomni\s*book\b/i.test(fullText);
  }

  const isNotAmd = p.meta.cpu_brand !== 'AMD' && !/\b(?:amd|ryzen|ryz\d*)\b/i.test(fullText);
  const hasSeries3Code = /\b(?:core(?:\s+ultra)?|ultra|ci?|u)\s*[3579]\s*-?\s*3\d{2}[a-z0-9]*\b/i.test(fullText);
  const hasSeries3Text = (p.meta.cpu_brand === 'Intel' || /\bintel\b/i.test(fullText)) && /\b(?:serie\s*3|series\s*3|3[aª]\s*serie)\b/i.test(fullText);
  const isIntelTarget = isNotAmd && (hasSeries3Code || hasSeries3Text);

  return { lenovo: isLenovoTarget, hp: isHpTarget, intel: isIntelTarget };
}

function matchesQuickFilter(p, quick) {
  switch (quick) {
    case 'esposti':     return Boolean(p.esposto);
    case 'non_esposti': return !p.esposto;
    case 'changed':     return p.delta !== 0;
    case 'restock':     return Boolean(p.esposto && p.giacenza <= 1);
    default:            return true;
  }
}

function renderList() {
  updateFilterBadge();
  const q = document.getElementById('searchInput').value;
  const sortBy = document.getElementById('sortSelect').value;
  const quick = document.getElementById('quickFilter').value;
  const fTarget = document.getElementById('fTarget').value;
  const fBrand = document.getElementById('fBrand').value;
  const fScreen = document.getElementById('fScreen').value;
  const fGpu = document.getElementById('fGpu').value;
  const fRam = document.getElementById('fRam').value;
  const fSsd = document.getElementById('fSsd').value;
  const fMaxPrice = parseFloat(document.getElementById('fMaxPrice').value);

  const scored = [];
  for (const p of PRODUCTS) {
    if (!matchesQuickFilter(p, quick)) continue;
    if (fTarget) {
      const tf = getTargetFlags(p);
      if (fTarget === 'all_target' && !tf.lenovo && !tf.hp && !tf.intel) continue;
      if (fTarget === 'lenovo' && !tf.lenovo) continue;
      if (fTarget === 'hp' && !tf.hp) continue;
      if (fTarget === 'intel' && !tf.intel) continue;
    }
    if (fBrand && p.meta.marchio !== fBrand) continue;
    if (fScreen && p.meta.schermo !== fScreen) continue;
    if (fGpu && p.meta.gpu_tipo !== fGpu) continue;
    if (fRam && p.meta.ram !== fRam) continue;
    if (fSsd && p.meta.ssd !== fSsd) continue;
    if (!isNaN(fMaxPrice) && (p.meta.prezzo === null || p.meta.prezzo > fMaxPrice)) continue;

    if (KPI_SUBFILTER) {
      if (KPI_SUBFILTER.mode === 'esposti' && !p.esposto) continue;
      if (KPI_SUBFILTER.mode === 'variazioni' && p.delta === 0) continue;
      if (KPI_SUBFILTER.brand && p.meta.marchio !== KPI_SUBFILTER.brand) continue;
      if (KPI_SUBFILTER.categoria && p.meta.categoria !== KPI_SUBFILTER.categoria) continue;
      if (KPI_SUBFILTER.cpu && p.meta.cpu_brand !== KPI_SUBFILTER.cpu) continue;
    }

    const score = scoreProductSearch(p, q);
    if (score > 0) scored.push({ p, score });
  }

  const hasQuery = Boolean(q.trim());
  const sortFn = SORTERS[sortBy] || SORTERS.esposto;
  scored.sort((a, b) => (hasQuery && b.score !== a.score) ? (b.score - a.score) : sortFn(a.p, b.p));

  const filtered = scored.map(x => x.p);
  renderKpiUI();
  document.getElementById('count-lbl').textContent = `(${filtered.length}/${PRODUCTS.length})`;

  const container = document.getElementById('productList');
  if (!filtered.length) {
    container.innerHTML = `<div style="text-align:center;color:var(--muted);padding:34px 0;">Nessun prodotto trovato.</div>`;
    return;
  }

  container.innerHTML = filtered.map(renderCard).join('');
}

document.getElementById('productList').addEventListener('click', async (e) => {
  const trigger = e.target.closest('[data-action]');
  if (!trigger) return;
  const card = trigger.closest('.card');
  if (!card) return;
  const id = Number(card.dataset.id);

  switch (trigger.dataset.action) {
    case 'copy-mw': {
      const mw = trigger.dataset.mw || '';
      const ok = await copyTextToClipboard(mw);
      showToast(ok ? `Codice MW ${mw} copiato!` : `Codice MW: ${mw}`);
      break;
    }
    case 'qty-dec':   updateQty(id, -1); break;
    case 'qty-inc':   updateQty(id, 1); break;
    case 'esposto':   toggleEsposto(id); break;
    case 'price':     editPrice(id); break;
    case 'scan-ean':  openEanScanner(id); break;
    case 'note-toggle': {
      const box = document.getElementById(`note-box-${id}`);
      if (!box) break;
      const open = box.style.display === 'none';
      box.style.display = open ? 'block' : 'none';
      if (open) {
        const inp = document.getElementById(`note-${id}`);
        if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
      }
      break;
    }
    case 'note-save': saveNote(id); break;
    case 'enrich':    enrichProduct(id); break;
    case 'delete':    deleteProduct(id); break;
  }
});

document.getElementById('productList').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.matches('input[data-action="note-input"]')) {
    e.preventDefault();
    const card = e.target.closest('.card');
    if (card) saveNote(Number(card.dataset.id));
  }
});

function getTodayShortIt() {
  const now = new Date();
  const dd = String(now.getDate()).padStart(2, '0');
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const yy = String(now.getFullYear()).slice(-2);
  return `${dd}/${mm}/${yy}`;
}

function buildReportText(targetFilter) {
  const promoter = (document.getElementById('repPromoter').value || 'Lorenzo Iannelli').trim();
  const store = (document.getElementById('repStore').value || 'Mediaworld Bergamo 2, Orio al Serio').trim();
  const dateStr = (document.getElementById('repDate').value || getTodayShortIt()).trim();
  const hours = (document.getElementById('repHours').value || '10:30 - 19:30').trim();

  localStorage.setItem('wms_rep_promoter', promoter);
  localStorage.setItem('wms_rep_store', store);
  localStorage.setItem('wms_rep_hours', hours);

  const soldItems = PRODUCTS.filter(p => {
    if (p.delta >= 0) return false;
    if (targetFilter === 'Intel') return p.meta.cpu_brand === 'Intel';
    return p.meta.marchio.toLowerCase() === targetFilter.toLowerCase();
  });

  let out = `Nome promoter: ${promoter}\n`;
  out += `Punto Vendita: ${store}\n`;
  out += `Data attività e orario: ${dateStr} ${hours}\n\n\n\n`;

  if (soldItems.length === 0) {
    out += `(Nessuna vendita registrata oggi per ${targetFilter})`;
    return { text: out, count: 0 };
  }

  const blocks = soldItems.map(p => {
    const brand = p.meta.marchio.trim();
    const rawTitle = (p.titolo || '').trim();
    const fullDesc = (brand && brand !== 'Altro' && !rawTitle.toLowerCase().startsWith(brand.toLowerCase()))
      ? `${brand} ${rawTitle}`
      : rawTitle;
    const qtySold = Math.abs(p.delta);
    let priceStr = 'N/A';
    if (p.meta.prezzo !== null && p.meta.prezzo !== undefined) {
      priceStr = Number.isInteger(p.meta.prezzo)
        ? String(p.meta.prezzo)
        : String(p.meta.prezzo).replace('.', ',');
    }
    return [
      `Brand e descrizione prodotto: ${fullDesc}`,
      `Codice MW prodotto: ${p.codice_mw || ''}`,
      `Quantità: ${qtySold}`,
      `Prezzo di vendita: ${priceStr}`
    ].join('\n');
  });

  out += blocks.join('\n\n');
  return { text: out, count: soldItems.length };
}

function renderReportBrandChips() {
  const brandCounts = {};
  let intelSold = 0;

  for (const p of PRODUCTS) {
    const sold = p.delta < 0 ? Math.abs(p.delta) : 0;
    const br = p.meta.marchio;
    brandCounts[br] = (brandCounts[br] || 0) + sold;
    if (p.meta.cpu_brand === 'Intel') {
      intelSold += sold;
    }
  }

  const brands = Object.keys(brandCounts).sort((a, b) => {
    if (a.toLowerCase() === 'lenovo') return -1;
    if (b.toLowerCase() === 'lenovo') return 1;
    return brandCounts[b] - brandCounts[a];
  });

  const options = ['Intel', ...brands];
  const container = document.getElementById('reportBrandChips');
  container.innerHTML = options.map(opt => {
    const cnt = opt === 'Intel' ? intelSold : (brandCounts[opt] || 0);
    const sel = REPORT_FILTER === opt ? 'selected' : '';
    return `<button type="button" class="kpi-chip ${sel}" onclick="selectReportFilter('${esc(opt)}')">${esc(opt)}: <strong>${cnt}</strong></button>`;
  }).join('');
}

async function selectReportFilter(filterName) {
  REPORT_FILTER = filterName;
  renderReportBrandChips();
  const { text, count } = buildReportText(filterName);
  const ta = document.getElementById('repPreview');
  ta.value = text;
  const ok = await copyTextToClipboard(text, ta);
  if (count === 0) {
    showToast(`Nessuna vendita oggi per ${filterName}`);
  } else if (ok) {
    showToast(`Report ${filterName} (${count} mod.) copiato!`);
  } else {
    showToast('Report generato (usa Copia sotto)');
  }
}

function refreshReportPreview() {
  const { text } = buildReportText(REPORT_FILTER);
  document.getElementById('repPreview').value = text;
}

async function copyReportManual() {
  const { text } = buildReportText(REPORT_FILTER);
  const ta = document.getElementById('repPreview');
  ta.value = text;
  const ok = await copyTextToClipboard(text, ta);
  showToast(ok ? `Report ${REPORT_FILTER} copiato negli appunti!` : 'Seleziona il testo e copia manualmente');
}

function openReportModal() {
  document.getElementById('repPromoter').value = localStorage.getItem('wms_rep_promoter') || 'Lorenzo Iannelli';
  document.getElementById('repStore').value = localStorage.getItem('wms_rep_store') || 'Mediaworld Bergamo 2, Orio al Serio';
  document.getElementById('repHours').value = localStorage.getItem('wms_rep_hours') || '10:30 - 19:30';
  document.getElementById('repDate').value = getTodayShortIt();

  const hasLenovo = PRODUCTS.some(p => p.meta.marchio.toLowerCase() === 'lenovo');
  REPORT_FILTER = (!hasLenovo && PRODUCTS.length > 0) ? (PRODUCTS[0].meta.marchio || 'Intel') : 'Lenovo';

  openSheet('reportModal');
  selectReportFilter(REPORT_FILTER);
}

let _eanTargetId = null;
let _eanStream = null;
let _eanScanActive = false;
let _zxingLoadPromise = null;

function ensureZxingLoaded() {
  if (window.ZXing) return Promise.resolve(window.ZXing);
  if (_zxingLoadPromise) return _zxingLoadPromise;
  _zxingLoadPromise = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = 'https://cdn.jsdelivr.net/npm/@zxing/library@0.21.3/umd/index.min.js';
    s.async = true;
    s.onload = () => window.ZXing ? resolve(window.ZXing) : reject(new Error('ZXing non inizializzato'));
    s.onerror = () => { _zxingLoadPromise = null; reject(new Error('Impossibile caricare decoder ZXing')); };
    document.head.appendChild(s);
  });
  return _zxingLoadPromise;
}

function decodeCanvasWithZxing(ZXing, canvas) {
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const rgba = imgData.data;
  const len = canvas.width * canvas.height;
  const luminances = new Uint8ClampedArray(len);
  for (let i = 0, j = 0; i < rgba.length; i += 4, j++) {
    luminances[j] = ((rgba[i] * 77 + rgba[i + 1] * 150 + rgba[i + 2] * 29) >> 8);
  }
  const source = new ZXing.PlanarYUVLuminanceSource(
    luminances, canvas.width, canvas.height, 0, 0, canvas.width, canvas.height, false
  );
  const bitmap = new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(source));
  const hints = new Map();
  hints.set(ZXing.DecodeHintType.POSSIBLE_FORMATS, [
    ZXing.BarcodeFormat.EAN_13,
    ZXing.BarcodeFormat.EAN_8,
    ZXing.BarcodeFormat.UPC_A,
    ZXing.BarcodeFormat.UPC_E,
    ZXing.BarcodeFormat.CODE_128
  ]);
  hints.set(ZXing.DecodeHintType.TRY_HARDER, true);
  const reader = new ZXing.MultiFormatReader();
  reader.setHints(hints);
  const res = reader.decode(bitmap);
  return res ? res.getText() : null;
}

function stopEanCamera() {
  _eanScanActive = false;
  if (_eanStream) {
    _eanStream.getTracks().forEach(t => t.stop());
    _eanStream = null;
  }
  const video = document.getElementById('eanVideo');
  if (video) video.srcObject = null;
}

function closeEanModal() {
  stopEanCamera();
  closeSheet('eanScanModal');
}

async function onEanDetected(id, digits) {
  if (!_eanScanActive && !id) return;
  stopEanCamera();
  if (navigator.vibrate) navigator.vibrate(80);
  document.getElementById('eanManualInput').value = digits;
  await saveEanValue(id, digits);
}

async function handleEanPhotoFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!file || !_eanTargetId) return;
  const statusEl = document.getElementById('eanScanStatus');
  statusEl.textContent = 'Analisi foto in corso...';
  statusEl.style.display = 'block';
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = URL.createObjectURL(file);
    });
    const maxW = 1280;
    const scale = img.width > maxW ? (maxW / img.width) : 1;
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(img.width * scale);
    canvas.height = Math.round(img.height * scale);
    canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
    URL.revokeObjectURL(img.src);

    let raw = null;
    if ('BarcodeDetector' in window) {
      const detector = new BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128'] });
      const codes = await detector.detect(canvas);
      if (codes && codes.length) raw = codes[0].rawValue;
    } else {
      const ZXing = await ensureZxingLoaded();
      raw = decodeCanvasWithZxing(ZXing, canvas);
    }
    const digits = String(raw || '').replace(/\D/g, '');
    if (digits.length === 12 || digits.length === 13) {
      statusEl.style.display = 'none';
      await onEanDetected(_eanTargetId, digits);
    } else {
      statusEl.textContent = 'Nessun EAN valido rilevato nella foto: riprova più vicino o inserisci a mano.';
    }
  } catch (e) {
    statusEl.textContent = 'Codice non leggibile dalla foto: riprova con più luce o digita l\'EAN.';
  }
}

async function openEanScanner(id) {
  const p = PRODUCTS.find(x => x.id === id);
  if (!p) return;
  _eanTargetId = id;
  document.getElementById('eanProductLabel').textContent = p.titolo;
  document.getElementById('eanManualInput').value = p.ean || '';
  const camBox = document.getElementById('eanCameraBox');
  const statusEl = document.getElementById('eanScanStatus');
  camBox.style.display = 'none';
  statusEl.style.display = 'none';
  openSheet('eanScanModal');

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    statusEl.textContent = 'Fotocamera live non disponibile (richiede HTTPS): usa "Scatta foto" o inserisci a mano.';
    statusEl.style.display = 'block';
    return;
  }

  const hasNative = ('BarcodeDetector' in window);
  let ZXing = null;
  if (!hasNative) {
    statusEl.textContent = 'Caricamento scanner Firefox/Safari...';
    statusEl.style.display = 'block';
    try {
      ZXing = await ensureZxingLoaded();
      statusEl.style.display = 'none';
    } catch (e) {
      statusEl.textContent = 'Scanner live offline non disponibile su Firefox/Safari: usa "Scatta foto" o digita l\'EAN.';
      return;
    }
  }

  try {
    _eanStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false
    });
    const video = document.getElementById('eanVideo');
    video.srcObject = _eanStream;
    await video.play();
    camBox.style.display = 'block';
    _eanScanActive = true;

    if (hasNative) {
      const detector = new BarcodeDetector({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128'] });
      const scanLoop = async () => {
        if (!_eanScanActive) return;
        try {
          if (video.readyState >= 2) {
            const codes = await detector.detect(video);
            for (const c of codes) {
              const digits = String(c.rawValue || '').replace(/\D/g, '');
              if (digits.length === 12 || digits.length === 13) {
                await onEanDetected(id, digits);
                return;
              }
            }
          }
        } catch (e) {}
        if (_eanScanActive) requestAnimationFrame(scanLoop);
      };
      requestAnimationFrame(scanLoop);
    } else {
      const canvas = document.createElement('canvas');
      const zxingLoop = async () => {
        if (!_eanScanActive) return;
        try {
          if (video.readyState >= 2 && video.videoWidth > 0) {
            const targetW = Math.min(800, video.videoWidth);
            const scale = targetW / video.videoWidth;
            canvas.width = targetW;
            canvas.height = Math.round(video.videoHeight * scale);
            canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
            const raw = decodeCanvasWithZxing(ZXing, canvas);
            const digits = String(raw || '').replace(/\D/g, '');
            if (digits.length === 12 || digits.length === 13) {
              await onEanDetected(id, digits);
              return;
            }
          }
        } catch (e) {}
        if (_eanScanActive) setTimeout(zxingLoop, 220);
      };
      setTimeout(zxingLoop, 250);
    }
  } catch (err) {
    statusEl.textContent = 'Permesso fotocamera negato: usa "Scatta foto" oppure digita l\'EAN qui sotto.';
    statusEl.style.display = 'block';
  }
}

async function submitManualEan(e) {
  e.preventDefault();
  if (!_eanTargetId) return;
  const val = document.getElementById('eanManualInput').value.trim();
  await saveEanValue(_eanTargetId, val);
}

async function saveEanValue(id, rawEan) {
  const { ok, data } = await apiFetch(`/api/ean/${id}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ ean: rawEan })
  });
  if (!ok) {
    showToast(data.error || 'Errore salvataggio EAN');
    return;
  }
  if (data && data.id) {
    const idx = PRODUCTS.findIndex(x => x.id === id);
    if (idx !== -1) PRODUCTS[idx] = prepareSearchIndex(data);
    updateSingleCard(id);
  }
  closeEanModal();
  showToast(`EAN ${data.ean || rawEan} salvato!`);
}

async function updateQty(id, delta) {
  const idx = PRODUCTS.findIndex(x => x.id === id);
  if (idx === -1) return;
  const p = PRODUCTS[idx];
  const prevQty = p.giacenza;
  const prevDelta = p.delta;

  p._pendingQty = (p._pendingQty || 0) + 1;
  p.giacenza = Math.max(0, p.giacenza + delta);
  p.delta = p.giacenza - p.giacenza_base;
  updateSingleCard(id);

  const { ok, data } = await apiFetch(`/api/qty/${id}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ delta })
  });
  p._pendingQty = Math.max(0, (p._pendingQty || 1) - 1);

  if (!ok) {
    p.giacenza = prevQty;
    p.delta = prevDelta;
    updateSingleCard(id);
    showToast(data.error || 'Errore di rete: giacenza ripristinata');
    return;
  }
  if (p._pendingQty === 0 && data && data.id) {
    const currIdx = PRODUCTS.findIndex(x => x.id === id);
    if (currIdx !== -1) PRODUCTS[currIdx] = prepareSearchIndex(data);
    updateSingleCard(id);
  }
}

async function toggleEsposto(id) {
  const idx = PRODUCTS.findIndex(x => x.id === id);
  if (idx === -1) return;
  const p = PRODUCTS[idx];
  const prevEsposto = p.esposto;

  p._pendingEsp = (p._pendingEsp || 0) + 1;
  p.esposto = p.esposto ? 0 : 1;
  updateSingleCard(id);

  const { ok, data } = await apiFetch(`/api/esposto/${id}`, { method: 'POST' });
  p._pendingEsp = Math.max(0, (p._pendingEsp || 1) - 1);

  if (!ok) {
    p.esposto = prevEsposto;
    updateSingleCard(id);
    showToast(data.error || 'Errore di rete: stato esposto ripristinato');
    return;
  }
  if (p._pendingEsp === 0 && data && data.id) {
    const currIdx = PRODUCTS.findIndex(x => x.id === id);
    if (currIdx !== -1) PRODUCTS[currIdx] = prepareSearchIndex(data);
    updateSingleCard(id);
  }
}

async function editPrice(id) {
  const idx = PRODUCTS.findIndex(x => x.id === id);
  if (idx === -1) return;
  const p = PRODUCTS[idx];
  const curr = (p.meta.prezzo !== null && p.meta.prezzo !== undefined) ? String(p.meta.prezzo).replace('.', ',') : '';
  const input = prompt(`Nuovo prezzo (€) per ${p.titolo} (lascia vuoto per N/A):`, curr);
  if (input === null) return;

  const trimmed = input.trim();
  let parsed = null;
  if (trimmed !== '') {
    const num = parseFloat(trimmed.replace(/[^0-9.,]/g, '').replace(',', '.'));
    if (isNaN(num) || num < 0) {
      showToast('Prezzo non valido');
      return;
    }
    parsed = Math.round(num * 100) / 100;
  }

  const prevPrice = p.meta.prezzo;
  p.meta.prezzo = parsed;
  updateSingleCard(id);

  const { ok, data } = await apiFetch(`/api/price/${id}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ prezzo: parsed })
  });
  if (!ok) {
    p.meta.prezzo = prevPrice;
    updateSingleCard(id);
    showToast(data.error || 'Errore salvataggio prezzo');
    return;
  }
  if (data && data.id) {
    const currIdx = PRODUCTS.findIndex(x => x.id === id);
    if (currIdx !== -1) PRODUCTS[currIdx] = prepareSearchIndex(data);
    updateSingleCard(id);
  }
  showToast(parsed === null ? 'Prezzo impostato su N/A' : 'Prezzo aggiornato');
}

async function saveNote(id) {
  const note = document.getElementById(`note-${id}`).value;
  const { ok, data } = await apiFetch(`/api/note/${id}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ note })
  });
  if (!ok) {
    showToast(data.error || 'Errore salvataggio nota');
    return;
  }
  const idx = PRODUCTS.findIndex(x => x.id === id);
  if (idx !== -1 && data && data.id) {
    PRODUCTS[idx] = prepareSearchIndex(data);
    const nb = document.getElementById(`note-box-${id}`);
    if (nb) nb.style.display = 'none';
    updateSingleCard(id);
  }
  showToast('Nota salvata');
}

async function fetchFromUrl() {
  const url = document.getElementById('fetchUrl').value.trim();
  if (!url) return;
  const btn = document.getElementById('fetchBtn');
  btn.textContent = '...';
  const { ok, data } = await apiFetch('/api/fetch', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ url })
  });
  btn.textContent = 'Leggi';
  if (!ok) { showToast(data.error || 'Errore lettura link'); return; }
  document.getElementById('pTitle').value = data.titolo || '';
  document.getElementById('pMw').value = data.codice_mw || '';
  document.getElementById('pEan').value = data.ean || '';
  document.getElementById('pSourceUrl').value = data.source_url || '';
  const specs = data.specifiche || {};
  document.getElementById('pPrice').value = specs['Prezzo EUR'] || specs['Prezzo'] || '';
  document.getElementById('pSpecsJson').value = JSON.stringify(specs);
  showToast('Scheda estratta: verifica e salva');
}

async function saveProduct(e) {
  e.preventDefault();
  const payload = {
    titolo: document.getElementById('pTitle').value,
    codice_mw: document.getElementById('pMw').value,
    ean: document.getElementById('pEan').value,
    prezzo: document.getElementById('pPrice').value,
    giacenza: parseInt(document.getElementById('pQty').value || '0', 10),
    esposto: document.getElementById('pEsposto').checked,
    source_url: document.getElementById('pSourceUrl').value,
    specifiche: document.getElementById('pSpecsJson').value
  };
  const { ok, data } = await apiFetch('/api/save', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  if (!ok) { showToast(data.error || 'Errore salvataggio'); return; }
  document.getElementById('saveForm').reset();
  document.getElementById('fetchUrl').value = '';
  document.getElementById('pSpecsJson').value = '{}';
  closeSheet('addModal');
  showToast('Prodotto salvato!');
  loadProducts();
}

async function importCsv(e) {
  e.preventDefault();
  const fileInput = document.getElementById('csvFile');
  if (!fileInput.files.length) return;
  const fd = new FormData();
  fd.append('csv_file', fileInput.files[0]);
  const { ok, data } = await apiFetch('/api/import-csv', { method: 'POST', body: fd });
  showToast(data.message || data.error || 'Operazione completata');
  if (ok) {
    fileInput.value = '';
    closeSheet('menuModal');
    loadProducts();
  }
}

async function enrichProduct(id) {
  const url = document.getElementById(`enrich-${id}`).value.trim();
  if (!url) return;
  const { ok, data } = await apiFetch(`/api/enrich/${id}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ url })
  });
  if (!ok) { showToast(data.error || 'Errore aggiornamento'); return; }
  showToast('Scheda tecnica integrata!');
  loadProducts();
}

async function deleteProduct(id) {
  if (!confirm('Eliminare definitivamente questo prodotto?')) return;
  const { ok, data } = await apiFetch(`/api/delete/${id}`, { method: 'POST' });
  if (!ok) { showToast(data.error || 'Errore eliminazione'); return; }
  PRODUCTS = PRODUCTS.filter(x => x.id !== id);
  renderList();
  showToast('Prodotto eliminato');
}

async function submitCloseDay(e) {
  e.preventDefault();
  const pinInput = document.getElementById('closeDayPin');
  const pin = (pinInput.value || '').trim();
  if (!pin) return;

  const btn = document.getElementById('closeDayBtn');
  btn.textContent = 'Verifica...';
  btn.disabled = true;

  const { ok, data } = await apiFetch('/api/close-day', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ pin })
  });

  btn.textContent = 'Conferma & Chiudi giornata';
  btn.disabled = false;

  if (!ok) {
    pinInput.value = '';
    pinInput.focus();
    showToast(data.error || 'PIN errato');
    return;
  }

  pinInput.value = '';
  closeSheet('closeDayModal');
  showToast('Backup salvato e contatori azzerati!');
  loadProducts();
}

function isStandaloneMode() {
  return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
}

function updateInstallBtnState() {
  const btn = document.getElementById('installMenuBtn');
  if (!btn) return;
  btn.style.display = isStandaloneMode() ? 'none' : 'flex';
}

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  _deferredInstallPrompt = e;
  updateInstallBtnState();
});

window.addEventListener('appinstalled', () => {
  _deferredInstallPrompt = null;
  updateInstallBtnState();
  closeSheet('menuModal');
  showToast('App installata sulla schermata Home!');
});

async function installPwaApp() {
  if (_deferredInstallPrompt) {
    _deferredInstallPrompt.prompt();
    const { outcome } = await _deferredInstallPrompt.userChoice;
    _deferredInstallPrompt = null;
    if (outcome === 'accepted') {
      updateInstallBtnState();
      closeSheet('menuModal');
    }
    return;
  }
  showToast('Apri menu browser (⋮) → Installa app / Aggiungi a Home');
}

updateInstallBtnState();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').then(reg => { reg.update(); }).catch(() => {});
}

loadProducts();
</script>
</body>
</html>"""

HTML_SPA_ETAG = f'W/"{hashlib.sha256(HTML_SPA.encode("utf-8")).hexdigest()[:16]}"'


async def login_page(request: Request):
    return HTMLResponse(render_login())


async def login_submit(request: Request):
    ip = request.headers.get("X-Forwarded-For", request.client.host if request.client else "unknown")
    now = time.time()

    for k in [k for k, v in LOGIN_ATTEMPTS.items() if v["until"] and now >= v["until"]]:
        LOGIN_ATTEMPTS.pop(k, None)

    rec = LOGIN_ATTEMPTS.get(ip, {"count": 0, "until": 0})
    if now < rec["until"]:
        wait = int(rec["until"] - now)
        return HTMLResponse(render_login(f"Troppi tentativi. Riprova tra {wait}s."), status_code=429)

    form = await request.form()
    password = str(form.get("password") or "").strip()
    remember = str(form.get("remember") or "")

    if check_password_hash(PWD_HASH, password):
        LOGIN_ATTEMPTS.pop(ip, None)
        resp = RedirectResponse("/", status_code=303)
        set_session_cookie(resp, remember=(remember == "1"))
        return resp

    rec["count"] += 1
    if rec["count"] >= MAX_ATTEMPTS:
        rec["until"] = now + LOCKOUT_SECONDS
        rec["count"] = 0
    LOGIN_ATTEMPTS[ip] = rec
    return HTMLResponse(render_login("Password errata."), status_code=401)


async def logout(request: Request):
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp


async def index(request: Request):
    if request.headers.get("if-none-match") == HTML_SPA_ETAG:
        return Response(status_code=304, headers={"ETag": HTML_SPA_ETAG, "Cache-Control": "no-cache"})
    return HTMLResponse(HTML_SPA, headers={"ETag": HTML_SPA_ETAG, "Cache-Control": "no-cache"})


async def api_products(request: Request):
    with closing(get_db()) as conn:
        meta = conn.execute("SELECT COUNT(*) AS cnt, COALESCE(MAX(updated_at), '') AS last_upd FROM prodotti").fetchone()
        etag = f'W/"{meta["cnt"]}-{meta["last_upd"]}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        rows = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti ORDER BY esposto DESC, titolo ASC").fetchall()
    return JSONResponse([serialize_product(r) for r in rows], headers={"ETag": etag, "Cache-Control": "no-cache"})


async def api_fetch(request: Request):
    data = await request.json()
    url = (data.get("url") or "").strip()
    try:
        scraped = await asyncio.to_thread(scrape_mw, url)
        return JSONResponse(scraped)
    except Exception as e:
        return JSONResponse({"error": f"Errore lettura link: {e}"}, status_code=400)


async def api_save(request: Request):
    data = await request.json()
    titolo = (data.get("titolo") or "").strip()
    codice_mw = normalize_mw(data.get("codice_mw"))
    ean = normalize_ean(data.get("ean"))
    giacenza = max(0, int(data.get("giacenza") or 0))
    esposto = 1 if data.get("esposto") else 0

    raw_specs = data.get("specifiche") or {}
    if isinstance(raw_specs, str):
        try:
            spec_dict = json.loads(raw_specs)
        except Exception:
            spec_dict = {}
    elif isinstance(raw_specs, dict):
        spec_dict = dict(raw_specs)
    else:
        spec_dict = {}

    raw_price = data.get("prezzo")
    if raw_price is not None and str(raw_price).strip() != "":
        cleaned = RE_CLEAN_NUM.sub("", str(raw_price)).replace(",", ".")
        try:
            p_val = round(float(cleaned), 2)
            if p_val >= 0:
                spec_dict["Prezzo EUR"] = str(int(p_val)) if p_val.is_integer() else f"{p_val:.2f}".replace(".", ",")
                spec_dict.pop("Prezzo", None)
        except ValueError:
            return JSONResponse({"error": "Prezzo non valido"}, status_code=400)

    specifiche = json.dumps(spec_dict, ensure_ascii=False)
    source_url = data.get("source_url") or ""

    if not codice_mw and not ean:
        return JSONResponse({"error": "Inserisci almeno uno tra Codice MW (6 cifre) o EAN (13 cifre)."}, status_code=400)

    try:
        with DB_LOCK, closing(get_db()) as conn, conn:
            conn.execute(
                """INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, giacenza, giacenza_base, esposto, source_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (codice_mw, ean, titolo, specifiche, giacenza, giacenza, esposto, source_url),
            )
        return JSONResponse({"ok": True})
    except sqlite3.IntegrityError:
        return JSONResponse({"error": "Codice MW o EAN già presente nel database."}, status_code=409)


async def api_import_csv(request: Request):
    try:
        form = await request.form()
        csv_file = form.get("csv_file")
        if not csv_file:
            return JSONResponse({"error": "Nessun file selezionato."}, status_code=400)

        raw = await csv_file.read()
        content = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(content))
        inseriti = 0
        aggiornati = 0

        spec_cols = (
            "Marchio", "Modello", "Stato", "Prezzo EUR", "B.O.",
            "Codifica (data)", "CPU", "RAM GB", "SSD GB", "Schermo pollici", "GPU"
        )

        with DB_LOCK, closing(get_db()) as conn, conn:
            for row in reader:
                codice_mw = normalize_mw(row.get("Codice PIM") or row.get("Codice MW"))
                ean = normalize_ean(row.get("EAN"))
                if not codice_mw and not ean:
                    continue

                sigla = (row.get("Sigla completa") or "").strip()
                modello = (row.get("Modello") or "").strip()
                marchio = (row.get("Marchio") or "").strip()
                if sigla and modello and modello.lower() not in sigla.lower():
                    titolo = f"{modello} ({sigla})"
                else:
                    titolo = sigla or f"{marchio} {modello}".strip() or "Prodotto"

                try:
                    giacenza = max(0, int(float(row.get("Giacenza") or 0)))
                except ValueError:
                    giacenza = 0

                esp_raw = (row.get("Esposti") or "").strip().upper()
                esposto_new = 1 if esp_raw in ("SI", "SÌ", "1", "TRUE", "YES") else 0
                specs = {k: row[k].strip() for k in spec_cols if row.get(k) and row[k].strip()}

                existing = None
                if codice_mw:
                    existing = conn.execute("SELECT id, specifiche, esposto FROM prodotti WHERE codice_mw = ?", (codice_mw,)).fetchone()
                if not existing and ean:
                    existing = conn.execute("SELECT id, specifiche, esposto FROM prodotti WHERE ean = ?", (ean,)).fetchone()

                if existing:
                    try:
                        old_specs = json.loads(existing["specifiche"])
                    except Exception:
                        old_specs = {}
                    old_specs.update(specs)
                    esposto_upd = esposto_new if esp_raw else existing["esposto"]
                    conn.execute(
                        """UPDATE prodotti
                           SET titolo = ?, specifiche = ?, giacenza = ?, giacenza_base = ?, esposto = ?,
                               codice_mw = COALESCE(?, codice_mw), ean = COALESCE(?, ean),
                               updated_at = CURRENT_TIMESTAMP
                           WHERE id = ?""",
                        (titolo, json.dumps(old_specs, ensure_ascii=False), giacenza, giacenza, esposto_upd, codice_mw, ean, existing["id"]),
                    )
                    aggiornati += 1
                else:
                    conn.execute(
                        """INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, giacenza, giacenza_base, esposto)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (codice_mw, ean, titolo, json.dumps(specs, ensure_ascii=False), giacenza, giacenza, esposto_new),
                    )
                    inseriti += 1

        return JSONResponse({"message": f"CSV importato: {inseriti} nuovi, {aggiornati} aggiornati."})
    except Exception as e:
        return JSONResponse({"error": f"Errore CSV: {e}"}, status_code=400)


async def api_qty(request: Request):
    pid = int(request.path_params["pid"])
    data = await request.json()
    delta = int(data.get("delta", 0))
    with DB_LOCK, closing(get_db()) as conn, conn:
        conn.execute(
            "UPDATE prodotti SET giacenza = MAX(0, giacenza + ?), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (delta, pid),
        )
        row = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti WHERE id = ?", (pid,)).fetchone()
    return JSONResponse(serialize_product(row))


async def api_esposto(request: Request):
    pid = int(request.path_params["pid"])
    with DB_LOCK, closing(get_db()) as conn, conn:
        conn.execute(
            "UPDATE prodotti SET esposto = 1 - esposto, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (pid,),
        )
        row = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti WHERE id = ?", (pid,)).fetchone()
    return JSONResponse(serialize_product(row))


async def api_note(request: Request):
    pid = int(request.path_params["pid"])
    data = await request.json()
    note = str(data.get("note", ""))
    with DB_LOCK, closing(get_db()) as conn, conn:
        conn.execute(
            "UPDATE prodotti SET note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (note, pid),
        )
        row = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti WHERE id = ?", (pid,)).fetchone()
    return JSONResponse(serialize_product(row))


async def api_update_ean(request: Request):
    pid = int(request.path_params["pid"])
    data = await request.json()
    ean = normalize_ean(data.get("ean"))
    if not ean or len(ean) not in (12, 13):
        return JSONResponse({"error": "Inserisci un codice EAN valido (12 o 13 cifre)"}, status_code=400)

    try:
        with DB_LOCK, closing(get_db()) as conn, conn:
            conn.execute(
                "UPDATE prodotti SET ean = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (ean, pid),
            )
            row = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
        return JSONResponse(serialize_product(row))
    except sqlite3.IntegrityError:
        return JSONResponse({"error": "Questo codice EAN è già assegnato a un altro prodotto"}, status_code=409)


async def api_update_price(request: Request):
    pid = int(request.path_params["pid"])
    data = await request.json()
    raw_val = data.get("prezzo")
    new_price = None
    if raw_val is not None and str(raw_val).strip() != "":
        cleaned = RE_CLEAN_NUM.sub("", str(raw_val)).replace(",", ".")
        try:
            new_price = round(float(cleaned), 2)
        except ValueError:
            return JSONResponse({"error": "Prezzo non valido"}, status_code=400)

    with DB_LOCK, closing(get_db()) as conn, conn:
        row = conn.execute("SELECT specifiche FROM prodotti WHERE id = ?", (pid,)).fetchone()
        if not row:
            return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
        try:
            spec_dict = json.loads(row["specifiche"] or "{}")
        except Exception:
            spec_dict = {}
        if new_price is not None:
            formatted_price = str(int(new_price)) if new_price.is_integer() else f"{new_price:.2f}".replace(".", ",")
            spec_dict["Prezzo EUR"] = formatted_price
            spec_dict.pop("Prezzo", None)
        else:
            spec_dict.pop("Prezzo EUR", None)
            spec_dict.pop("Prezzo", None)

        conn.execute(
            "UPDATE prodotti SET specifiche = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(spec_dict, ensure_ascii=False), pid),
        )
        updated = conn.execute(f"SELECT {SELECT_PRODUCT_COLS} FROM prodotti WHERE id = ?", (pid,)).fetchone()
    return JSONResponse(serialize_product(updated))


async def api_enrich(request: Request):
    pid = int(request.path_params["pid"])
    data = await request.json()
    url = (data.get("url") or "").strip()
    try:
        scraped = await asyncio.to_thread(scrape_mw, url)
        with DB_LOCK, closing(get_db()) as conn, conn:
            row = conn.execute("SELECT specifiche, codice_mw, ean FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                return JSONResponse({"error": "Prodotto non trovato"}, status_code=404)
            try:
                specs = json.loads(row["specifiche"])
            except Exception:
                specs = {}
            specs.update(scraped["specifiche"])
            new_mw = row["codice_mw"] or normalize_mw(scraped["codice_mw"])
            new_ean = row["ean"] or normalize_ean(scraped["ean"])
            conn.execute(
                """UPDATE prodotti
                   SET specifiche = ?, codice_mw = ?, ean = ?, source_url = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (json.dumps(specs, ensure_ascii=False), new_mw, new_ean, url, pid),
            )
        return JSONResponse({"ok": True})
    except Exception as e:
        return JSONResponse({"error": f"Errore lettura link: {e}"}, status_code=400)


async def api_delete(request: Request):
    pid = int(request.path_params["pid"])
    with DB_LOCK, closing(get_db()) as conn, conn:
        conn.execute("DELETE FROM prodotti WHERE id = ?", (pid,))
    return JSONResponse({"ok": True})


async def api_close_day(request: Request):
    try:
        data = await request.json()
    except Exception:
        data = {}
    pin = str(data.get("pin") or "").strip()
    if not pin or not check_password_hash(CLOSE_PIN_HASH, pin):
        return JSONResponse({"error": "PIN errato"}, status_code=403)
    await asyncio.to_thread(run_nightly_backup_and_reset)
    return JSONResponse({"ok": True})


async def download_backup(request: Request):
    latest_file = os.path.join(BACKUP_DIR, "giacenze_latest.csv")
    if not os.path.exists(latest_file):
        await asyncio.to_thread(run_nightly_backup_and_reset)
    return FileResponse(latest_file, media_type="text/csv", filename="giacenze_backup.csv")


async def pwa_manifest(request: Request):
    return JSONResponse({
        "name": "droid-wms — Gestionale Reparto",
        "short_name": "droid-wms",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#000000",
        "theme_color": "#000000",
        "orientation": "portrait",
        "icons": [
            {
                "src": "/icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable"
            }
        ]
    })


async def pwa_sw(request: Request):
    js = """const CACHE = 'droid-wms-v335';
self.addEventListener('install', e => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(['/manifest.json', '/icon.svg'])).catch(() => {}));
});
self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.pathname === '/manifest.json' || url.pathname === '/icon.svg') {
    e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
  }
});"""
    return Response(js, media_type="application/javascript")


async def pwa_icon(request: Request):
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <rect width="512" height="512" rx="112" fill="#000000"/>
  <rect x="28" y="28" width="456" height="456" rx="92" fill="none" stroke="#26262a" stroke-width="12"/>
  <path d="M128 176l128-64 128 64v160l-128 64-128-64z" fill="none" stroke="#e11d48" stroke-width="26" stroke-linejoin="round"/>
  <path d="M128 176l128 64 128-64M256 240v160" fill="none" stroke="#f4f4f5" stroke-width="22" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""
    return Response(svg, media_type="image/svg+xml")


routes = [
    Route("/manifest.json", pwa_manifest, methods=["GET"]),
    Route("/sw.js", pwa_sw, methods=["GET"]),
    Route("/icon.svg", pwa_icon, methods=["GET"]),
    Route("/login", login_page, methods=["GET"]),
    Route("/login", login_submit, methods=["POST"]),
    Route("/logout", logout, methods=["GET"]),
    Route("/", index, methods=["GET"]),
    Route("/api/products", api_products, methods=["GET"]),
    Route("/api/fetch", api_fetch, methods=["POST"]),
    Route("/api/save", api_save, methods=["POST"]),
    Route("/api/import-csv", api_import_csv, methods=["POST"]),
    Route("/api/qty/{pid:int}", api_qty, methods=["POST"]),
    Route("/api/esposto/{pid:int}", api_esposto, methods=["POST"]),
    Route("/api/note/{pid:int}", api_note, methods=["POST"]),
    Route("/api/ean/{pid:int}", api_update_ean, methods=["POST"]),
    Route("/api/price/{pid:int}", api_update_price, methods=["POST"]),
    Route("/api/enrich/{pid:int}", api_enrich, methods=["POST"]),
    Route("/api/delete/{pid:int}", api_delete, methods=["POST"]),
    Route("/api/close-day", api_close_day, methods=["POST"]),
    Route("/api/backup/download", download_backup, methods=["GET"]),
]

app = Starlette(routes=routes, middleware=[Middleware(GZipMiddleware, minimum_size=500), Middleware(AuthMiddleware)])
