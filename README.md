# droid-wms (v6.1.4)

Gestionale mobile-first (PWA) per il controllo inventario, giacenze, prezzi, esposizione in corsia e prodotti target in punto vendita di elettronica, progettato per girare localmente su Android (**Termux** su Samsung Galaxy S22) ed essere esposto in HTTPS tramite tunnel **ngrok**.

### Novità v6.1.4 (dati affidabili e usabilità in negozio)

- **Report vendite solo di oggi:** conta le vendite nette del giorno, esclude le creazioni prodotto e avvisa se ci sono movimenti di giorni precedenti non chiusi. *Annulla* rifiuta le creazioni e i movimenti superati da modifiche successive; lo scambio di posizione non perde più lo stato *esposto*.
- **Catalogo più preciso:** i pollici non vengono più confusi con la RAM (es. "16 512 ... 15" ora è 15″), riconosce le sigle tablet ("13P", "8+256WF", RAM 6 GB), le AIO e i Tower senza schermo; il Target Lenovo comprende solo gli *Slim 5* (non più l'IdeaPad 5i); bucket e Target HP coincidono; GPU con Ti/SUPER/XT e Arc serie B; "1.299" nei CSV vale 1299 €.
- **Mappa leggibile anche senza colori:** lucine piene, con anello, tratteggiate o vuote, con legenda; selezione visibile anche nel tema chiaro; area di tocco più ampia; pulsante *Lucine grandi* con scorrimento laterale.
- **Colori personalizzati sempre leggibili:** il testo nei colori scelti viene corretto automaticamente per il contrasto (4.5:1) sul tema attivo.
- **Posiziona PC dalla mappa:** chiede conferma se il PC è già esposto altrove e non sovrascrive più uno slot occupato nel frattempo.
- **Import CSV robusto:** una riga in conflitto viene scartata da sola (con motivo nel messaggio) invece di bloccare tutto, file Excel in Windows-1252 supportati, intestazioni con spazi, variazione di oggi mantenuta, limite 5 MB.
- **Varie:** la fotocamera si spegne anche se chiudi lo scanner mentre chiede il permesso; copia PIM/report con alternativa se gli appunti non sono disponibili; la lista si aggiorna coerente con i filtri dopo una modifica; dialog *Personalizza* sistemato; CSS della mappa nei layer.

### Novità v6.1.3 (stabilità e sicurezza)

- **Fine della schermata bianca dopo riavvii o scadenza del cookie ngrok:** il Service Worker non intercetta più navigazione, `/login` e `/api/` (Network-Only) e mette in cache solo asset statici validi (mai HTML o errori 5xx); il client API invia `ngrok-skip-browser-warning` e segnala in chiaro tunnel giù o pagina intermedia, con pulsante *Ricarica pagina*.
- **Backup coerenti anche in WAL** tramite SQLite Online Backup API, verificati con `integrity_check`, permessi `600`; la rotazione (30) non cancella più i backup manuali o pre-migrazione.
- **Vincoli di integrità sul DB:** indice univoco sugli slot (`tavolo`, `lato`, `posizione`) e trigger di validazione, aggiunti con migrazione idempotente preceduta da backup verificato `pre_vincoli_*.db`.
- **Sicurezza:** banner del login non più iniettabile, errori 500 senza dettagli interni, input di posizione e quantità validati, cookie `Secure` in HTTPS.
- **Termux:** log di server e tunnel in append con rotazione (`*.prev.log`), CA bundle per ngrok sotto `termux-chroot`, DNS anche IPv6.

---

## Caratteristiche principali

- **Architettura modulare (v6.x):** separazione netta tra controller HTTP (`Starlette`), repository SQLite (`WAL` mode + ledger movimenti + tabella tavoli), servizi di dominio (`catalog`, `csv_importer`, `reports`, `auth`) e frontend vanilla ES6.
- **Mappa Esposizione dall'Alto (UCS Orizzontale) & Pulsante `📍 Dov'è`:**
  - Layout top-down orizzontale fedele al reparto: **Smart Bar** sull'ala sinistra (testo dal basso verso l'alto), **Monitor** sull'ala destra (testo dall'alto verso il basso) e 6 tavoli centrali su 2 file con corridoio in mezzo (*Professionali*, *Gaming*, *Scuola e Tempo Libero 2* sopra; *Bancali*, *Ultraportabilità*, *Scuola e Tempo Libero 1* sotto).
  - Ogni tavolo gestisce 2 file (**Interna** sul corridoio ed **Esterna**) con **8 lucine interattive** per fila e nomi personalizzabili.
  - **Segnalazione cromatica live collegata a ricerca e filtri:** lucine **blu** sugli slot occupati quando non ci sono filtri attivi; lucine **verdi** sui modelli che corrispondono alla ricerca/filtri e **rosse** sugli slot occupati da altri modelli.
  - **Gestione conflitti e sincronizzazione `ESPOSTO`:** assegnare una lucina imposta automaticamente `ESPOSTO: SÌ`, mentre impostare `ESPOSTO: NO` spegne e azzera la posizione; in caso di slot già occupato, l'app chiede conferma per **scambiare** i due PC oppure **sostituire** liberando il vecchio.
- **UI Ottimistica & Surgical DOM Patching:** le variazioni di quantità (`+1` / `-1`) e lo stato `ESPOSTO` reagiscono istantaneamente aggiornando solo la singola card interessata, senza ricostruire l'intera lista né alterare lo scroll.
- **Ricerca istantanea e filtro rapido variazioni:** ricerca multi-termine con matching per prefisso su singola lettera e matching compatto senza spazi (es. `slim5`, `omnibook5`), oltre all'attivazione diretta del filtro variazioni (`+n` / `-n`) dalle card.
- **Report Giornalieri pronti da copiare:** generazione automatica dei riepiloghi vendite suddivisi per **Lenovo**, **Intel 3ª Serie** e **HP** (*OmniBook 5*, *OmniBook 7*, *OmniBook X*, *Altri HP* con calcolo della media prezzo).
- **Tema Chiaro/Scuro & Paint Color Picker a 4 target:** personalizzazione cromatica locale con selettore HSV stile Paint applicabile separatamente a **Colore Principale**, **Esposto / Target**, **Variazione `−`** e **Variazione `+`**.
- **Ledger movimenti con funzione Annulla (Undo):** ogni variazione di giacenza viene tracciata su SQLite (`movimenti`) con possibilità di annullamento immediato dal toast.
- **Scanner EAN multi-browser con validazione GTIN:**
  - Rilevamento live nativo tramite `BarcodeDetector` su Chrome/Chromium.
  - Fallback automatico su **Firefox e Safari** tramite `@zxing/library` (caricato on-demand) e acquisizione da scatto fotografico (`<input capture="environment">`).
  - Verifica matematica del check-digit **Modulo-10** (EAN-13, EAN-8, UPC-A) per prevenire letture errate.
- **Classificazione automatica Target & Parser multi-marca:**
  - **Target Lenovo:** Notebook *Yoga*, *IdeaPad Slim 5*, gaming *LOQ* / *Legion* e Tablet target codificati (*Yoga Tab Plus*, *Idea Tab Pro*, *Yoga Tab*).
  - **Target HP:** gamma *HP OmniBook 5 / 7 / X* (escluso *OmniBook 3*).
  - **Target Intel 3ª serie:** processori *Intel Core* e *Core Ultra* serie 300.
  - Estrazione automatica di RAM, SSD, pollici display e GPU dedicata su Lenovo, HP (inclusi HyperX/Omen/Victus), Asus, Acer, Samsung, MSI, Apple e Dell.
- **Importazione CSV idempotente:** rilevamento automatico del separatore (`;` o `,`), aggiornamento giacenze/specifiche per PIM o EAN e preservazione di prezzi, note, stato esposto e posizioni esistenti.
- **Sicurezza & Persistenza:**
  - Autenticazione con cookie firmati HMAC-SHA256 (durata 10 anni con spunta *"Ricorda questo dispositivo per sempre"*).
  - Credenziali salvate esclusivamente come hash salted (`scrypt`) in `.env` con permessi `600`.
  - Protezione CSRF (`Sec-Fetch-Site` + header `X-Requested-With`), rate-limit sul login e header di sicurezza (`CSP`, `X-Frame-Options: DENY`, `nosniff`).
  - Chiusura giornata protetta da PIN con backup automatico del database e azzeramento dei contatori giornalieri.
  - Backup tramite SQLite Online Backup API (coerenti anche in WAL) e vincoli di integrità su slot e giacenze.

---

## Struttura del progetto

```text
~/gestionale-mw/
├── app.py                     # Controller HTTP (Starlette), routing, middleware sicurezza
├── config.py                  # Configurazione immutabile (dataclass) e regole Target
├── database.py                # Connection manager SQLite WAL, ProductRepository, tavoli e backup
├── services/
│   ├── auth.py                # Sessioni HMAC, verifica hash scrypt, rate-limit, guardie CSRF
│   ├── catalog.py             # Checksum GTIN/EAN, parser hardware multi-marca, regole Target
│   ├── csv_importer.py        # Parser e importazione idempotente CSV inventario
│   └── reports.py             # Generatore report giornalieri Lenovo, Intel 3ª e HP
├── scripts/
│   └── wms-loop.sh            # Riavvio automatico con log in append e rotazione (usato dal boot)
├── tests/
│   └── test_wms.py            # Suite di test automatici (unittest)
├── static/
│   ├── index.html             # Markup semantico PWA con <dialog> nativi e vista Mappa UCS
│   ├── manifest.json          # Manifest PWA standalone
│   ├── sw.js                  # Service Worker (Network-Only per navigazione/API, Cache-First asset statici)
│   ├── css/
│   │   └── app.css            # Cascade layers (@layer), Design Tokens CSS, tema chiaro/scuro e mappa
│   └── js/
│       ├── api.js             # Client fetch centralizzato (CSRF, header ngrok, errori di rete chiari)
│       ├── scanner.js         # Classe BarcodeScanner (BarcodeDetector + ZXing + foto)
│       └── app.js             # State management, DOM patching, mappa luci e Paint picker
├── backups/                   # Backup SQLite verificati (rotazione ultimi 30 automatici, manuali preservati)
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

Poiché Android non espone `/etc/resolv.conf`, configura i DNS per Termux (anche IPv6, per le reti dati solo-IPv6). Lo script di avvio lo rifà a ogni boot:

```bash
printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 2606:4700:4700::1111\nnameserver 2001:4860:4860::8888\n" > $PREFIX/etc/resolv.conf
```

---

## Avvio automatico (Termux:Boot + tmux)

Lo script `~/.termux/boot/start-wms.sh` avvia all'accensione del dispositivo sia il server Uvicorn (`127.0.0.1:8000`) sia il tunnel ngrok in due sessioni `tmux` separate (`server` e `tunnel`). Entrambi girano dentro `scripts/wms-loop.sh`, che li riavvia in caso di crash scrivendo i log **in append** (`server.log`, `ngrok.log`) con rotazione a 1 MiB in `*.prev.log`: il traceback di un crash non viene più sovrascritto al riavvio. `SSL_CERT_FILE` punta al CA bundle di Termux, così ngrok sotto `termux-chroot` non segnala più `x509: certificate signed by unknown authority`.

In `~/.termux/boot/` deve esserci **solo** questo script (Termux:Boot li esegue tutti): il vecchio `start-gestionale.sh` è archiviato in `~/.termux/boot-disabled/`.

```bash
mkdir -p ~/.termux/boot
cat << 'EOF' > ~/.termux/boot/start-wms.sh
#!/data/data/com.termux/files/usr/bin/sh
# droid-wms: avvio automatico (Termux:Boot) di server Uvicorn e tunnel ngrok in tmux.
# Rilanciabile a mano in qualsiasi momento: ~/.termux/boot/start-wms.sh
APP_DIR="$HOME/gestionale-mw"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
export PATH="$HOME:$HOME/.local/bin:$PREFIX/bin:$PATH"

# DNS per ngrok sotto termux-chroot. Anche IPv6: su reti solo-IPv6 (dati
# mobili) 8.8.8.8 risulta "network is unreachable" e il tunnel resta giù.
printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\nnameserver 2606:4700:4700::1111\nnameserver 2001:4860:4860::8888\n" > "$PREFIX/etc/resolv.conf"

# CA bundle per ngrok (Go) sotto termux-chroot: evita
# "x509: certificate signed by unknown authority" nel controllo aggiornamenti.
export SSL_CERT_FILE="$PREFIX/etc/tls/cert.pem"

termux-wake-lock
sshd 2>/dev/null

tmux kill-session -t server 2>/dev/null
tmux kill-session -t tunnel 2>/dev/null

# Log in append con rotazione a 1 MiB (*.prev.log): i crash non cancellano più il traceback.
tmux new-session -d -s server "cd $APP_DIR && exec sh $APP_DIR/scripts/wms-loop.sh $APP_DIR/server.log 2 ./venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log"
tmux new-session -d -s tunnel "cd $APP_DIR && exec sh $APP_DIR/scripts/wms-loop.sh $APP_DIR/ngrok.log 3 env SSL_CERT_FILE=$SSL_CERT_FILE termux-chroot $PREFIX/bin/ngrok http --log=stdout --url=IL-TUO-DOMINIO.ngrok-free.dev 8000"
EOF
chmod 700 ~/.termux/boot/start-wms.sh
```

Per avviare o riavviare manualmente i servizi in qualsiasi momento:

```bash
~/.termux/boot/start-wms.sh
```

Per riavviare solo il server (es. dopo un aggiornamento del codice), lasciando attivo il tunnel:

```bash
tmux kill-session -t server
tmux new-session -d -s server "cd ~/gestionale-mw && exec sh scripts/wms-loop.sh ~/gestionale-mw/server.log 2 ./venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log"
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
| `GET` | `/api/products` | Restituisce l'intero inventario serializzato con metadati hardware, posizione e flag Target |
| `POST` | `/api/products` | Crea un nuovo prodotto in inventario |
| `DELETE` | `/api/products/{id}` | Elimina definitivamente un prodotto |
| `POST` | `/api/qty/{id}` | Incrementa o decrementa la giacenza (`delta`) e registra il movimento |
| `POST` | `/api/undo/{mid}` | Annulla un movimento specifico ripristinando la giacenza precedente |
| `GET` | `/api/movements` | Elenca gli ultimi movimenti registrati nella giornata |
| `GET` | `/api/reports` | Genera i report giornalieri formattati per Lenovo, Intel 3ª e HP |
| `POST` | `/api/esposto/{id}` | Aggiorna lo stato di esposizione (`true` / `false`, azzerando tavolo/slot se `false`) |
| `GET` | `/api/tavoli` | Restituisce l'elenco dei 6 tavoli del reparto con i rispettivi nomi |
| `POST` | `/api/tavoli` | Aggiorna i nomi personalizzati dei 6 tavoli |
| `POST` | `/api/posizione/{id}` | Assegna tavolo, fila e lucina (`1`–`8`) gestendo scambio o sostituzione in caso di conflitto |
| `POST` | `/api/price/{id}` | Aggiorna o azzera (`N/A`) il prezzo del prodotto |
| `POST` | `/api/ean/{id}` | Valida (Modulo-10) e salva il codice EAN sul prodotto |
| `POST` | `/api/note/{id}` | Salva o aggiorna le note testuali sul prodotto |
| `POST` | `/api/import-csv` | Importa e sincronizza un file CSV esportato dal gestionale del negozio |
| `GET` | `/api/backups` | Elenca i backup SQLite disponibili |
| `POST` | `/api/close-day` | Verifica il PIN, crea un backup, rimuove gli articoli a `0` e azzera i delta |

---

## Sviluppo e Trasparenza AI

Questo software è un progetto **FOSS (Free and Open Source Software)** progettato e realizzato in collaborazione con **Gemini** (Google AI), adottando un approccio di *vibe coding* iterativo orientato alla qualità architetturale, alla sicurezza e alla manutenibilità del codice.

L'intero ciclo di sviluppo — dalla definizione dei requisiti operativi sul campo fino al refactoring modulare (`v6.x`), alla progettazione della mappa UCS orizzontale, alla scrittura della suite di test e alla stesura della documentazione — è frutto della sinergia tra direzione umana e pair programming assistito da intelligenza artificiale, mantenendo piena trasparenza verso la community open source.
