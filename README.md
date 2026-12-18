# droid-wms

**Il magazzino del reparto in tasca: inventario, esposizione e report vendite da un'app sul telefono, senza server, senza abbonamenti, senza cloud.**

droid-wms è una web app installabile (PWA) per chi lavora in un reparto di elettronica di consumo: tiene sotto controllo giacenze, prezzi, prodotti esposti e prodotti target dei brand, e a fine turno prepara da sola i report vendite da inviare. Gira interamente su uno smartphone Android, che fa da server, ed è raggiungibile in sicurezza da qualunque telefono tramite HTTPS.

> Versione attuale: **6.3.0**

---

## Perché esiste

In corsia le informazioni sono sparse: il gestionale aziendale dice quanti pezzi ci sono, ma non *dove* sono esposti, quali contano per gli obiettivi dei brand o cosa è stato venduto oggi. droid-wms mette tutto in un'unica schermata pensata per il pollice, da usare anche mentre si parla con un cliente.

## Cosa fa

### 📦 Inventario sempre aggiornato
- Ricerca istantanea con le abbreviazioni da corsia: `slim5`, `omnibook5`, `rtx 4060` trovano subito il prodotto.
- `+1` / `−1` con un tocco; ogni movimento è registrato e si annulla dal messaggio di conferma.
- **Movimenti di oggi**: il registro della giornata, con *Annulla* su ogni riga ancora annullabile.
- **+ Nuovo** sempre a portata di pollice: se cerchi un prodotto che non esiste, il modulo parte già compilato con quello che hai scritto, legge l'EAN dalla fotocamera e ti avvisa se il prodotto c'è già.
- Filtri per marca, RAM, SSD, scheda video, prezzo massimo, esposti, da riassortire, variati oggi. I filtri attivi sono sempre visibili: si tolgono uno per uno o tutti insieme con *Azzera*.
- Import del CSV esportato dal gestionale del negozio: aggiorna giacenze e specifiche senza perdere prezzi, note e posizioni. Le righe problematiche (anche un EAN già legato a un altro PIM) vengono scartate una per una, con il motivo.

### 🗺️ Mappa del reparto
- Vista dall'alto dei tavoli espositivi: due file per tavolo, otto posizioni ("lucine") per fila.
- Ricerca e filtri si accendono sulla mappa: vedi subito *dove* sono esposti i modelli che cerchi.
- Stati riconoscibili anche senza colori (piena, con anello, tratteggiata, vuota) e modalità *Lucine grandi* per l'uso a una mano.
- Tocca una lucina per agire sul posto: `+1` / `−1`, prezzo, sposta, spegni. La barra in alto dice quanti esposti sono già sul tavolo e quanti restano da posizionare.
- Assegna, sposta, scambia o spegni una posizione: i conflitti vengono sempre chiesti, mai risolti di nascosto.
- Pulsante **📍 Dov'è** su ogni prodotto.

### 🎯 Prodotti target riconosciuti da soli
- Dalle sigle commerciali (es. `LEN LOQ RYZ7 16 512 RYZ7-7445HS RTX4050-6 15`) l'app ricava marca, CPU, RAM, SSD, pollici e GPU dedicata.
- Classifica in automatico i prodotti delle campagne Lenovo, HP OmniBook 5/7/X e Intel Core Ultra serie 3.

### 📊 Report di fine turno pronti da copiare
- Riepilogo delle vendite di oggi per campagna, con prezzi e medie (per modello e per pezzo venduto), in un testo pronto da incollare in chat.
- Chiusura giornata protetta da PIN, con backup automatico del database.

### 📷 Scanner EAN
- Lettura dei codici a barre dalla fotocamera (nativa su Chrome, con alternativa per Firefox e Safari) o da una foto.
- Controllo della cifra di verifica GTIN contro le letture sbagliate.

### 🎨 Pensata per l'uso vero
- Tema chiaro e scuro, colori personalizzabili (il testo si corregge da solo per restare leggibile).
- Interfaccia ottimistica: i tocchi rispondono subito, la lista non salta e non perde lo scroll.
- Si installa come app nella schermata Home, con la sua icona.

---

## Come funziona

```text
 Telefono-server (Termux)                              Qualsiasi telefono
┌───────────────────────────────────────┐            ┌──────────────────┐
│ Uvicorn + Starlette  ──  SQLite (WAL) │ ◄─ HTTPS ─ │  PWA (browser)   │
│        ▲                              │   ngrok    └──────────────────┘
│   tmux + Termux:Boot: avvio e         │
│   riavvio automatici, log ruotati     │
└───────────────────────────────────────┘
```

- **Backend:** Python, Starlette/Uvicorn, SQLite in modalità WAL. Nessun servizio esterno, nessun database da amministrare.
- **Frontend:** HTML, CSS (cascade layers e design token) e JavaScript vanilla a moduli ES. Nessun framework, nessun build step.
- **Niente dati vecchi:** il Service Worker mette in cache solo gli asset statici; dati e login passano sempre dalla rete.
- **Dati al sicuro:** backup con la SQLite Online Backup API verificati con `integrity_check`, vincoli di integrità su posizioni e giacenze, migrazioni idempotenti precedute da backup.

### Sicurezza
- Password e PIN salvati solo come hash `scrypt` nel file `.env` (permessi `600`, fuori da git).
- Cookie di sessione firmati HMAC-SHA256, `HttpOnly`, `SameSite`, `Secure` su HTTPS.
- Protezione CSRF, rate limit su login e PIN di chiusura, Content Security Policy e header di sicurezza.
- **Esci da tutti i dispositivi** dal menu: invalida in un colpo ogni sessione aperta (telefono perso, password condivisa per sbaglio).
- Senza `.env` l'app non ripiega su password o chiavi predefinite: le funzioni protette restano disattivate finché non le configuri.
- Gli errori interni non vengono mai mostrati al client.

---

## Installazione (Android + Termux)

### 1. Dipendenze

```bash
pkg update && pkg upgrade -y
pkg install -y python git tmux proot
git clone https://github.com/iannellilorenzo/droid-wms.git ~/gestionale-mw
cd ~/gestionale-mw
python -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
```

### 2. Credenziali e configurazione (`.env`)

Genera `.env` con una chiave casuale e gli hash di password e PIN (l'input è nascosto e non resta nella cronologia della shell):

```bash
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

Facoltativo: anche l'intestazione dei report si configura in `.env`, così i dati personali non finiscono mai nel codice. Le voci mancanti vengono semplicemente omesse.

```bash
cat >> .env << 'EOF'
PROMOTER_NAME=Nome Cognome
STORE_NAME=Nome del negozio
SHIFT_HOURS=10:00 - 19:00
EOF
```

### 3. DNS per ngrok

Android non espone `/etc/resolv.conf`: configura resolver IPv4 e IPv6 (lo script di avvio lo rifà a ogni boot).

```bash
printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 2606:4700:4700::1111\nnameserver 2001:4860:4860::8888\n" > $PREFIX/etc/resolv.conf
```

### 4. Avvio automatico (Termux:Boot)

Crea `~/.termux/boot/start-wms.sh`. Termux:Boot esegue tutti gli script della cartella, quindi tienine uno solo. Server e tunnel girano in due sessioni `tmux` dentro `scripts/wms-loop.sh`, che li riavvia in caso di crash e scrive i log in append con rotazione a 1 MiB.

```bash
mkdir -p ~/.termux/boot
cat << 'EOF' > ~/.termux/boot/start-wms.sh
#!/data/data/com.termux/files/usr/bin/sh
APP_DIR="$HOME/gestionale-mw"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
export PATH="$HOME:$HOME/.local/bin:$PREFIX/bin:$PATH"

printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 2606:4700:4700::1111\nnameserver 2001:4860:4860::8888\n" > "$PREFIX/etc/resolv.conf"
export SSL_CERT_FILE="$PREFIX/etc/tls/cert.pem"   # CA bundle per ngrok sotto termux-chroot

termux-wake-lock
sshd 2>/dev/null

tmux kill-session -t server 2>/dev/null
tmux kill-session -t tunnel 2>/dev/null
tmux new-session -d -s server "cd $APP_DIR && exec sh $APP_DIR/scripts/wms-loop.sh $APP_DIR/server.log 2 ./venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log"
tmux new-session -d -s tunnel "cd $APP_DIR && exec sh $APP_DIR/scripts/wms-loop.sh $APP_DIR/ngrok.log 3 env SSL_CERT_FILE=$SSL_CERT_FILE termux-chroot $PREFIX/bin/ngrok http --log=stdout --url=IL-TUO-DOMINIO.ngrok-free.dev 8000"
EOF
chmod 700 ~/.termux/boot/start-wms.sh
```

Per riavviare solo il server dopo un aggiornamento del codice:

```bash
tmux kill-session -t server
tmux new-session -d -s server "cd ~/gestionale-mw && exec sh scripts/wms-loop.sh ~/gestionale-mw/server.log 2 ./venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log"
```

---

## Sviluppo

### Struttura

```text
app.py                  Controller HTTP (Starlette), routing, middleware di sicurezza
config.py               Configurazione (dataclass) e regole dei prodotti target
database.py             SQLite WAL: prodotti, movimenti, tavoli, backup e migrazioni
services/
  auth.py               Sessioni firmate, hash scrypt, rate limit, CSRF
  catalog.py            Parser delle sigle multi-marca, GTIN, regole target
  csv_importer.py       Import CSV idempotente, riga per riga
  reports.py            Report giornalieri
scripts/wms-loop.sh     Supervisore con riavvio e rotazione dei log
static/                 PWA: index.html, sw.js, manifest, icons/, css/
static/js/              Moduli ES senza build: app (avvio ed eventi), state, ui, theme,
                        filters, list, map, dialogs, new-product, ean, scanner, api
tests/test_wms.py       Test automatici (unittest)
```

### Test

```bash
./venv/bin/python -W error::SyntaxWarning -m py_compile app.py config.py database.py services/*.py tests/test_wms.py
./venv/bin/python -m unittest discover -s tests -v
```

### API principali

| Metodo | Endpoint | Descrizione |
| :--- | :--- | :--- |
| `GET` | `/api/products` | Inventario con metadati hardware, posizione e target |
| `POST` | `/api/products` | Crea un prodotto |
| `DELETE` | `/api/products/{id}` | Elimina un prodotto |
| `POST` | `/api/qty/{id}` | Varia la giacenza e registra il movimento |
| `POST` | `/api/undo/{mid}` | Annulla un movimento |
| `GET` | `/api/reports` | Report giornalieri |
| `POST` | `/api/esposto/{id}` | Esposto sì/no (il "no" spegne la posizione) |
| `GET` `POST` | `/api/tavoli` | Nomi dei tavoli |
| `POST` | `/api/posizione/{id}` | Tavolo, fila e lucina, con scambio o sostituzione |
| `POST` | `/api/price/{id}` · `/api/ean/{id}` · `/api/note/{id}` | Prezzo, EAN (con verifica GTIN), note |
| `POST` | `/api/import-csv` | Import CSV (max 5 MB) |
| `GET` | `/api/backups` | Elenco backup |
| `POST` | `/api/close-day` | Chiusura giornata con PIN e backup |
| `GET` | `/api/movements` | Movimenti di oggi, con indicazione di quelli annullabili |
| `POST` | `/api/logout-all` | Invalida tutte le sessioni aperte |
| `GET` | `/health` | Stato di app e database (senza login), per monitoraggio |

---

## Ultime versioni

- **6.3.0 — più comoda col pollice:** bottone *+ Nuovo* con controllo dei doppioni, *Azzera* accanto ai filtri, etichette dei filtri attivi, intestazione più bassa, tasti più grandi, messaggi visibili anche sopra le finestre, un prezzo scritto male non cancella più quello esistente.
- **6.2.0 — in corsia senza giri:** azioni rapide dalla mappa, registro movimenti con Annulla, media HP anche per pezzo venduto, icona dell'app, *Esci da tutti i dispositivi*, endpoint `/health`, import CSV che non sovrascrive più un PIM per errore, frontend diviso in moduli.
- **6.1.4 — dati affidabili:** report solo sulle vendite di oggi, pollici non più confusi con la RAM, mappa leggibile senza colori, colori personalizzati sempre leggibili, import CSV riga per riga, fotocamera che si spegne sempre.
- **6.1.3 — stabilità e sicurezza:** niente più schermata bianca dopo i riavvii del tunnel, backup coerenti in WAL, vincoli di integrità sul database, login e messaggi d'errore blindati, log persistenti.

---

## Sviluppo assistito da AI

droid-wms è un progetto open source nato dall'esperienza sul campo e sviluppato in pair programming con assistenti AI (Gemini di Google e Claude di Anthropic): requisiti, scelte e revisione sono umani, buona parte del codice, dei test e della documentazione è scritta insieme all'AI. Lo dichiariamo apertamente, per trasparenza verso chi usa o contribuisce al progetto.
