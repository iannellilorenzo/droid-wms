#!/data/data/com.termux/files/usr/bin/sh
# Riavvia all'infinito un comando senza perdere i log dei crash.
#
# Uso: wms-loop.sh <file_log> <pausa_secondi> <comando> [argomenti...]
#
# - Il log è scritto in append, con una riga di avvio e una di uscita
#   (codice di uscita) a ogni giro: il traceback di un crash resta leggibile.
# - Rotazione per dimensione: oltre MAX_LOG_BYTES (default 1 MiB) il log
#   corrente diventa <nome>.prev.log (sovrascrivendo il precedente).
set -u

if [ "$#" -lt 3 ]; then
  echo "Uso: $0 <file_log> <pausa_secondi> <comando> [argomenti...]" >&2
  exit 2
fi

LOG_FILE="$1"
PAUSE="$2"
shift 2
MAX_LOG_BYTES="${MAX_LOG_BYTES:-1048576}"

rotate_log() {
  if [ -f "$LOG_FILE" ] && [ "$(wc -c < "$LOG_FILE")" -gt "$MAX_LOG_BYTES" ]; then
    mv -f "$LOG_FILE" "${LOG_FILE%.log}.prev.log"
  fi
}

while true; do
  rotate_log
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') avvio: $* ===" >> "$LOG_FILE"
  "$@" >> "$LOG_FILE" 2>&1
  code=$?
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') uscita con codice $code, riavvio tra ${PAUSE}s ===" >> "$LOG_FILE"
  sleep "$PAUSE"
done
