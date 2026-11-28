# droid-wms (v5.0.4)

Gestionale mobile-first (PWA) per il controllo inventario, giacenze, prezzi e prodotti target in punto vendita di elettronica, progettato per girare localmente su Android (**Termux**) ed essere esposto in HTTPS tramite tunnel **ngrok**.

---

## Caratteristiche principali

- **Architettura modulare (v5.x):** separazione netta tra controller HTTP (`Starlette`), repository SQLite (`WAL` mode + ledger movimenti), servizi di dominio e frontend vanilla ES6.
- **UI Ottimistica & Surgical DOM Patching:** le variazioni di quantità (`+1` / `-1`) e lo stato `ESPOSTO` reagiscono istantaneamente aggiornando solo la singola card interessata, senza ricostruire l'intera lista né alterare lo scroll.
- **Ledger movimenti con funzione Annulla (Undo):** ogni variazione di giacenza viene tracciata su SQLite (`movimenti`) con possibilità di annullamento immediato dal toast o consultazione nello storico giornaliero.
- **Scanner EAN multi-browser con validazione GTIN:**
  - Rilevamento live nativo tramite `BarcodeDetector` su Chrome/Chromium.
  - Fallback automatico su **Firefox e Safari** tramite `@zxing/library` (caricato on-demand) e acquisizione da scatto fotografico (`<input capture="environment">`).
  - Verifica matematica del check-digit **Modulo-10** (EAN-13, EAN-8, UPC-A) per prevenire letture errate.
- **Classificazione automatica Target (badge smeraldo):**
  - **Target Lenovo:** Notebook *Yoga*, *IdeaPad Slim 5*, gaming *LOQ* / *Legion* e Tablet target codificati (*Yoga Tab Plus*, *Idea Tab Pro*, *Yoga Tab*).
  - **Target HP:** gamma *HP OmniBook*.
  - **Target Intel 3ª serie:** processori *Intel Core* e *Core Ultra* serie 300.
- **Importazione CSV idempotente:** rilevamento automatico del separatore (`;` o `,`), aggiornamento giacenze/specifiche per PIM o EAN e preservazione di prezzi e stato esposto esistenti.
- **Sicurezza & Persistenza:**
  - Autenticazione con cookie firmati HMAC-SHA256 (durata 10 anni con spunta *"Ricorda questo dispositivo per sempre"*).
  - Credenziali salvate esclusivamente come hash salted (`scrypt`) in `.env` con permessi `600`.
  - Protezione CSRF (`Sec-Fetch-Site` + header `X-Requested-With`), rate-limit sul login e header di sicurezza (`CSP`, `X-Frame-Options: DENY`, `nosniff`).
  - Chiusura giornata protetta da PIN con backup automatico del database e azzeramento dei contatori giornalieri.

---

## Struttura del progetto

```text
~/gestionale-mw/
├── app.py                     # Controller HTTP (Starlette), routing, middleware sicurezza
├── config.py                  # Configurazione immutabile (dataclass) e regole Target
├── database.py                # Connection manager SQLite WAL, ProductRepository, ledger e backup
├── services/
│   ├── auth.py                # Sessioni HMAC, verifica hash scrypt, rate-limit, guardie CSRF
│   ├── catalog.py             # Checksum GTIN/EAN, parser hardware da titoli MW, regole Target
│   └── csv_importer.py        # Parser e importazione idempotente CSV inventario
├── tests/
│   └── test_wms.py            # Suite di test automatici (unittest)
├── static/
│   ├── index.html             # Markup semantico PWA con <dialog> nativi
│   ├── manifest.json          # Manifest PWA standalone
│   ├── sw.js                  # Service Worker (Network-First per HTML/API, Cache-First asset)
│   ├── css/
│   │   └── app.css            # Cascade layers (@layer) e Design Tokens CSS
│   └── js/
│       ├── api.js             # Client fetch centralizzato con header CSRF
│       ├── scanner.js         # Classe BarcodeScanner (BarcodeDetector + ZXing + foto)
│       └── app.js             # State management, event delegation e DOM patching
├── backups/                   # Backup automatici SQLite (rotazione ultimi 30 file)
└── .env                       # Segreti e hash credenziali (non tracciato da Git)
```

---

## Requisiti e Installazione (Termux)

### 1. Dipendenze di sistema e ambiente Python

```bash
pkg update && pkg upgrade -y
pkg install -y python git tmux proot
```

Crea l'ambiente virtuale e installa le dipendenze Python nella directory del progetto:

```bash
cd ~/gestionale-mw
python -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install starlette uvicorn werkzeug python-multipart
```

### 2. Configurazione sicura delle credenziali (`.env`)

Genera il file `.env` con una `SECRET_KEY` casuale a 256 bit e gli hash salted di password e PIN (l'input è nascosto e non resta nella cronologia della shell):

```bash
cd ~/gestionale-mw
./venv/bin/python - << 'EOF'
import getpass, os, secrets
from pathlib import Path
from werkzeug.security import generate_password_hash

pwd = getpass.getpass("Password login app: ").strip()
pin = getpass.getpass("PIN chiusura giornata: ").strip()
if not pwd or not pin:
    raise SystemExit("Errore: password e PIN obbligatori.")

env_path = Path(".env")
env_path.write_text(
    f"SECRET_KEY={secrets.token_hex(32)}\n"
    f"APP_PASSWORD_HASH={generate_password_hash(pwd)}\n"
    f"CLOSE_PIN_HASH={generate_password_hash(pin)}\n",
    encoding="utf-8",
)
os.chmod(env_path, 0o600)
print("File .env generato con permessi 600.")
EOF
```

### 3. Configurazione DNS per ngrok su Android

Poiché Android non espone `/etc/resolv.conf`, configura i DNS per Termux:

```bash
printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\n" > $PREFIX/etc/resolv.conf
```

---

## Avvio automatico (Termux:Boot + tmux)

Lo script `~/.termux/boot/start-wms.sh` avvia all'accensione del dispositivo sia il server Uvicorn (`127.0.0.1:8000`) sia il tunnel ngrok in due sessioni `tmux` separate (`server` e `tunnel`):

```bash
mkdir -p ~/.termux/boot
cat << 'EOF' > ~/.termux/boot/start-wms.sh
#!/data/data/com.termux/files/usr/bin/sh
export PATH="$HOME:$HOME/.local/bin:/data/data/com.termux/files/usr/bin:$PATH"
termux-wake-lock
sshd 2>/dev/null

tmux kill-session -t server 2>/dev/null
tmux kill-session -t tunnel 2>/dev/null

tmux new-session -d -s server 'cd ~/gestionale-mw && while true; do ./venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log > ~/gestionale-mw/server.log 2>&1; sleep 2; done'
tmux new-session -d -s tunnel 'while true; do /data/data/com.termux/files/usr/bin/ngrok http --log=stdout --url=IL-TUO-DOMINIO.ngrok-free.dev 8000 > ~/gestionale-mw/ngrok.log 2>&1; sleep 3; done'
EOF
chmod +x ~/.termux/boot/start-wms.sh
```

Per avviare o riavviare manualmente i servizi in qualsiasi momento:

```bash
~/.termux/boot/start-wms.sh
```

---

## Test automatici

Prima di ogni deploy o modifica al backend è possibile eseguire la suite di unit test (validazione GTIN, regole Target, migrazioni schema legacy, ledger movimenti/undo e import CSV):

```bash
cd ~/gestionale-mw
./venv/bin/python -W error::SyntaxWarning -m py_compile app.py config.py database.py services/*.py tests/test_wms.py
./venv/bin/python -m unittest discover -s tests -v
```

---

## Endpoint API principali

| Metodo | Endpoint | Descrizione |
| :--- | :--- | :--- |
| `GET` | `/api/products` | Restituisce l'intero inventario serializzato con metadati hardware e flag Target |
| `POST` | `/api/products` | Crea un nuovo prodotto in inventario |
| `DELETE` | `/api/products/{id}` | Elimina definitivamente un prodotto |
| `POST` | `/api/qty/{id}` | Incrementa o decrementa la giacenza (`delta`) e registra il movimento |
| `POST` | `/api/undo/{mid}` | Annulla un movimento specifico ripristinando la giacenza precedente |
| `GET` | `/api/movements` | Elenca gli ultimi movimenti registrati nella giornata |
| `POST` | `/api/esposto/{id}` | Aggiorna lo stato di esposizione (`true` / `false`) |
| `POST` | `/api/price/{id}` | Aggiorna o azzera (`N/A`) il prezzo del prodotto |
| `POST` | `/api/ean/{id}` | Valida (Modulo-10) e salva il codice EAN sul prodotto |
| `POST` | `/api/import-csv` | Importa e sincronizza un file CSV esportato dal gestionale del negozio |
| `GET` | `/api/backups` | Elenca i backup SQLite disponibili |
| `POST` | `/api/close-day` | Verifica il PIN, crea un backup, rimuove gli articoli a `0` e azzera i delta |

---

## Sviluppo e Trasparenza AI

Questo software è un progetto **FOSS (Free and Open Source Software)** progettato e realizzato in collaborazione con **Gemini** (Google AI), adottando un approccio di *vibe coding* iterativo orientato alla qualità architetturale, alla sicurezza e alla manutenibilità del codice.

L'intero ciclo di sviluppo — dalla definizione dei requisiti operativi sul campo fino al refactoring modulare (`v5.x`), alla scrittura della suite di test e alla stesura della documentazione — è frutto della sinergia tra direzione umana e pair programming assistito da intelligenza artificiale, mantenendo piena trasparenza verso la community open source.
