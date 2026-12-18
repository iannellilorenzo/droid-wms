from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from config import SETTINGS

DB_LOCK = threading.RLock()

BACKUP_KEEP = 30
TABLE_NAME_MAX = 40
# Solo i backup automatici (<prefisso>_AAAAMMGG_HHMMSS[_n].db) partecipano alla rotazione:
# quelli manuali o pre-migrazione (es. inventario_PRE_V610_..., pre_vincoli_...) non vengono mai cancellati.
ROTATING_BACKUP_RE = re.compile(r"^(?:auto|chiusura|inventario)_\d{8}_\d{6}(?:_\d+)?\.db$")

log = logging.getLogger("droid_wms.db")

# Vincoli di integrità aggiunti in modo idempotente e non distruttivo (nessun rebuild di tabella):
# indice univoco parziale sugli slot + trigger di validazione (SQLite non consente ADD CONSTRAINT CHECK).
SLOT_INDEX_NAME = "idx_prodotti_slot_unique"
SLOT_INDEX_SQL = (
    f"CREATE UNIQUE INDEX IF NOT EXISTS {SLOT_INDEX_NAME} "
    "ON prodotti(tavolo, lato, posizione) WHERE tavolo IS NOT NULL"
)
INTEGRITY_ERROR_MARKER = "droid-wms: valori prodotto non validi"
_INVALID_QTY_SQL = "NEW.giacenza < 0 OR NEW.giacenza_base < 0 OR NEW.esposto NOT IN (0, 1)"
_INVALID_SLOT_SQL = (
    "(NEW.tavolo IS NULL AND (NEW.lato IS NOT NULL OR NEW.posizione IS NOT NULL)) OR "
    "(NEW.tavolo IS NOT NULL AND (NEW.tavolo NOT BETWEEN 1 AND 6 "
    "OR NEW.lato IS NULL OR NEW.lato NOT IN ('interna', 'esterna') "
    "OR NEW.posizione IS NULL OR NEW.posizione NOT BETWEEN 1 AND 8))"
)
INTEGRITY_TRIGGERS: dict[str, str] = {
    "trg_prodotti_valida_insert": (
        "CREATE TRIGGER IF NOT EXISTS trg_prodotti_valida_insert BEFORE INSERT ON prodotti FOR EACH ROW "
        f"WHEN ({_INVALID_QTY_SQL}) OR ({_INVALID_SLOT_SQL}) "
        f"BEGIN SELECT RAISE(ABORT, '{INTEGRITY_ERROR_MARKER}'); END"
    ),
    "trg_prodotti_valida_qty": (
        "CREATE TRIGGER IF NOT EXISTS trg_prodotti_valida_qty "
        "BEFORE UPDATE OF giacenza, giacenza_base, esposto ON prodotti FOR EACH ROW "
        f"WHEN {_INVALID_QTY_SQL} "
        f"BEGIN SELECT RAISE(ABORT, '{INTEGRITY_ERROR_MARKER}'); END"
    ),
    "trg_prodotti_valida_slot": (
        "CREATE TRIGGER IF NOT EXISTS trg_prodotti_valida_slot "
        "BEFORE UPDATE OF tavolo, lato, posizione ON prodotti FOR EACH ROW "
        f"WHEN {_INVALID_SLOT_SQL} "
        f"BEGIN SELECT RAISE(ABORT, '{INTEGRITY_ERROR_MARKER}'); END"
    ),
}


class DomainError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def parse_specs_json(raw: Any) -> dict[str, str]:
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items() if v is not None and str(v).strip()}
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items() if v is not None and str(v).strip()}
    except Exception:
        pass
    return {}


class Database:
    def __init__(self, db_path: Path, backup_dir: Path) -> None:
        self.db_path = db_path
        self.backup_dir = backup_dir
        self._price_col = "prezzo"
        self._initialized = False

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            yield conn
        finally:
            conn.close()

    def ping(self) -> None:
        """Lettura minima per /health: solleva un'eccezione se il DB non risponde."""
        with self.connect() as conn:
            conn.execute("SELECT 1 FROM prodotti LIMIT 1").fetchall()

    def init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

        with DB_LOCK, self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS prodotti (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        codice_mw TEXT UNIQUE,
                        ean TEXT UNIQUE,
                        titolo TEXT NOT NULL,
                        specifiche TEXT NOT NULL DEFAULT '{}',
                        prezzo REAL,
                        giacenza INTEGER NOT NULL DEFAULT 0,
                        giacenza_base INTEGER NOT NULL DEFAULT 0,
                        esposto INTEGER NOT NULL DEFAULT 0,
                        note TEXT NOT NULL DEFAULT '',
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                cols = {row["name"] for row in conn.execute("PRAGMA table_info(prodotti)").fetchall()}
                if "prezzo" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN prezzo REAL")
                if "prezzo_eur" in cols:
                    conn.execute(
                        "UPDATE prodotti SET prezzo = prezzo_eur WHERE (prezzo IS NULL OR prezzo <= 0) AND prezzo_eur IS NOT NULL AND prezzo_eur > 0"
                    )
                self._price_col = "prezzo"

                if "giacenza_base" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN giacenza_base INTEGER NOT NULL DEFAULT 0")
                    conn.execute("UPDATE prodotti SET giacenza_base = giacenza")
                if "esposto" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN esposto INTEGER NOT NULL DEFAULT 0")
                if "specifiche" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN specifiche TEXT NOT NULL DEFAULT '{}'")
                if "note" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN note TEXT NOT NULL DEFAULT ''")
                if "tavolo" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN tavolo INTEGER")
                if "lato" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN lato TEXT")
                if "posizione" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN posizione INTEGER")

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tavoli (
                        id INTEGER PRIMARY KEY,
                        nome TEXT NOT NULL
                    )
                    """
                )
                default_tavoli = [
                    (1, "Bancali"),
                    (2, "Professionali"),
                    (3, "Ultraportabilità"),
                    (4, "Gaming"),
                    (5, "Scuola e Tempo Libero 1"),
                    (6, "Scuola e Tempo Libero 2"),
                ]
                for tid, tname in default_tavoli:
                    conn.execute("INSERT OR IGNORE INTO tavoli (id, nome) VALUES (?, ?)", (tid, tname))
                if "updated_at" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN updated_at TEXT")
                    conn.execute("UPDATE prodotti SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL")

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS movimenti (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        prodotto_id INTEGER,
                        titolo_snapshot TEXT NOT NULL,
                        delta INTEGER NOT NULL,
                        giacenza_prima INTEGER NOT NULL,
                        giacenza_dopo INTEGER NOT NULL,
                        motivo TEXT NOT NULL DEFAULT 'manuale',
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_esposto ON prodotti(esposto)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_codice_mw ON prodotti(codice_mw)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_ean ON prodotti(ean)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_movimenti_created ON movimenti(created_at DESC)")

        self._migrate_integrity_constraints()
        self._initialized = True

    def _migrate_integrity_constraints(self) -> None:
        """Aggiunge indice univoco sugli slot e trigger di validazione, una sola volta.

        - Idempotente: se tutto esiste già non fa nulla (nessun backup, nessuna scrittura).
        - Se nel DB ci sono già slot duplicati l'indice viene saltato con un warning, senza crash.
        - Su un DB con dati la migrazione è preceduta da un backup verificato non soggetto a rotazione;
          se il backup fallisce la migrazione viene rinviata e l'app parte comunque.
        """
        with DB_LOCK:
            with self.connect() as conn:
                existing = {
                    r["name"]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('index', 'trigger')")
                }
                missing_index = SLOT_INDEX_NAME not in existing
                missing_triggers = [name for name in INTEGRITY_TRIGGERS if name not in existing]
                if not missing_index and not missing_triggers:
                    return
                duplicates = []
                if missing_index:
                    duplicates = conn.execute(
                        """
                        SELECT tavolo, lato, posizione, COUNT(*) AS n
                          FROM prodotti
                         WHERE tavolo IS NOT NULL
                         GROUP BY tavolo, lato, posizione
                        HAVING COUNT(*) > 1
                        """
                    ).fetchall()
                has_data = bool(conn.execute("SELECT EXISTS(SELECT 1 FROM prodotti)").fetchone()[0])

            create_index = missing_index and not duplicates
            if duplicates:
                log.warning(
                    "Indice %s non creato: slot duplicati nel DB %s. Correggi le posizioni dalla mappa.",
                    SLOT_INDEX_NAME,
                    [(d["tavolo"], d["lato"], d["posizione"], d["n"]) for d in duplicates],
                )
            if not create_index and not missing_triggers:
                return

            if has_data:
                try:
                    backup = self.create_backup(prefix="pre_vincoli", rotate=False)
                except Exception:
                    log.exception("Backup pre-migrazione fallito: migrazione vincoli rinviata")
                    return
                log.warning("Backup verificato prima della migrazione vincoli: %s", backup.name)

            try:
                with self.connect() as conn:
                    conn.isolation_level = None
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        if create_index:
                            conn.execute(SLOT_INDEX_SQL)
                        for name in missing_triggers:
                            conn.execute(INTEGRITY_TRIGGERS[name])
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
            except Exception:
                log.exception("Migrazione vincoli fallita: rollback eseguito, DB invariato")
                return
            log.log(
                logging.WARNING if has_data else logging.INFO,
                "Migrazione vincoli completata (indice slot: %s, trigger: %s)",
                "creato" if create_index else "saltato",
                ", ".join(missing_triggers) or "nessuno",
            )

    PRODUCT_COLUMNS = (
        "id", "codice_mw", "ean", "titolo", "specifiche", "prezzo", "giacenza", "giacenza_base",
        "esposto", "tavolo", "lato", "posizione", "note", "updated_at",
    )

    def cols(self, alias: str | None = None) -> str:
        """Colonne prodotto per SELECT, tutte qualificate con l'alias se indicato."""
        prefix = f"{alias}." if alias else ""
        return ", ".join(
            f"{prefix}{self._price_col} AS prezzo" if col == "prezzo" else f"{prefix}{col}"
            for col in self.PRODUCT_COLUMNS
        )

    @property
    def select_cols(self) -> str:
        return self.cols()

    @property
    def price_column(self) -> str:
        return self._price_col

    def _unique_backup_path(self, prefix: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = self.backup_dir / f"{prefix}_{stamp}.db"
        counter = 1
        while dest.exists():
            dest = self.backup_dir / f"{prefix}_{stamp}_{counter}.db"
            counter += 1
        return dest

    @staticmethod
    def _remove_sqlite_files(path: Path) -> None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)

    def create_backup(self, prefix: str = "inventario", *, rotate: bool = True) -> Path:
        """Backup coerente anche in WAL tramite SQLite Online Backup API.

        La copia viene scritta su un file temporaneo nella cartella backup, verificata con
        PRAGMA integrity_check, convertita in journal_mode=DELETE (file singolo autonomo),
        protetta con permessi 600 e solo alla fine rinominata atomicamente nel nome definitivo.
        """
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        dest = self._unique_backup_path(prefix)
        tmp = self.backup_dir / f".{dest.name}.tmp"
        self._remove_sqlite_files(tmp)

        try:
            dst = sqlite3.connect(str(tmp))
            try:
                with DB_LOCK, self.connect() as src:
                    src.backup(dst)
                dst.execute("PRAGMA journal_mode = DELETE")
                result = dst.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise DomainError(f"Backup non valido (integrity_check: {result[0] if result else 'nessun esito'})", 500)
            finally:
                dst.close()
            Path(f"{tmp}-wal").unlink(missing_ok=True)
            Path(f"{tmp}-shm").unlink(missing_ok=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, dest)
        except Exception:
            self._remove_sqlite_files(tmp)
            raise

        if rotate:
            self.rotate_backups()
        return dest

    def rotate_backups(self, keep: int = BACKUP_KEEP) -> list[Path]:
        rotating = sorted(
            (p for p in self.backup_dir.glob("*.db") if ROTATING_BACKUP_RE.match(p.name)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        removed = rotating[keep:]
        for old_file in removed:
            old_file.unlink(missing_ok=True)
        return removed

    def close_day_and_reset(self) -> Path:
        self.ensure_initialized()
        backup_file = self.create_backup(prefix="chiusura")
        with DB_LOCK, self.connect() as conn:
            with conn:
                conn.execute("DELETE FROM prodotti WHERE giacenza <= 0")
                conn.execute("UPDATE prodotti SET giacenza_base = giacenza, updated_at = CURRENT_TIMESTAMP")
                conn.execute("DELETE FROM movimenti")
        with DB_LOCK, self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return backup_file


    def ensure_initialized(self) -> None:
        if self._initialized:
            return
        with DB_LOCK:
            if not self._initialized:
                self.init_schema()


class ProductRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def list_all(self) -> list[sqlite3.Row]:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            return conn.execute(
                f"SELECT {self.db.select_cols} FROM prodotti ORDER BY esposto DESC, titolo ASC"
            ).fetchall()

    def get_by_id(self, pid: int) -> sqlite3.Row:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            row = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
            if not row:
                raise DomainError("Prodotto non trovato", 404)
            return row

    def create(
        self,
        *,
        codice_mw: str | None,
        ean: str | None,
        titolo: str,
        prezzo: float | None,
        giacenza: int,
        note: str = "",
    ) -> sqlite3.Row:
        self.db.ensure_initialized()
        try:
            with DB_LOCK, self.db.connect() as conn:
                with conn:
                    cur = conn.execute(
                        f"""
                        INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, {self.db.price_column}, giacenza, giacenza_base, esposto, note)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (codice_mw, ean, titolo, json.dumps({}), prezzo, giacenza, giacenza, note.strip()),
                    )
                    pid = int(cur.lastrowid)
                    if giacenza > 0:
                        conn.execute(
                            """
                            INSERT INTO movimenti (prodotto_id, titolo_snapshot, delta, giacenza_prima, giacenza_dopo, motivo)
                            VALUES (?, ?, ?, 0, ?, 'creazione')
                            """,
                            (pid, titolo, giacenza, giacenza),
                        )
                    return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
        except sqlite3.IntegrityError as exc:
            if INTEGRITY_ERROR_MARKER in str(exc):
                raise DomainError("Valori prodotto non validi", 400) from exc
            raise DomainError("Codice PIM o EAN già presente in inventario", 409) from exc

    def delete(self, pid: int) -> None:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                cur = conn.execute("DELETE FROM prodotti WHERE id = ?", (pid,))
                if cur.rowcount == 0:
                    raise DomainError("Prodotto non trovato", 404)

    def adjust_quantity(self, pid: int, delta: int, motivo: str = "manuale") -> tuple[sqlite3.Row, int | None]:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                row = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                if not row:
                    raise DomainError("Prodotto non trovato", 404)
                before = int(row["giacenza"] or 0)
                after = max(0, before + delta)
                real_delta = after - before
                movement_id: int | None = None

                if real_delta != 0:
                    conn.execute(
                        "UPDATE prodotti SET giacenza = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (after, pid),
                    )
                    cur = conn.execute(
                        """
                        INSERT INTO movimenti (prodotto_id, titolo_snapshot, delta, giacenza_prima, giacenza_dopo, motivo)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (pid, row["titolo"], real_delta, before, after, motivo),
                    )
                    movement_id = int(cur.lastrowid)

                updated = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                return updated, movement_id

    def undo_movement(self, movement_id: int) -> sqlite3.Row:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                mov = conn.execute("SELECT * FROM movimenti WHERE id = ?", (movement_id,)).fetchone()
                if not mov:
                    raise DomainError("Movimento non trovato o già annullato", 404)
                pid = mov["prodotto_id"]
                if not pid:
                    raise DomainError("Prodotto non più esistente", 404)
                prod = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                if not prod:
                    raise DomainError("Prodotto non più esistente", 404)
                if mov["motivo"] == "creazione":
                    raise DomainError("La creazione di un prodotto non si annulla: elimina il prodotto", 409)

                current = int(prod["giacenza"] or 0)
                if current != int(mov["giacenza_dopo"]):
                    # Dopo questo movimento la giacenza è cambiata (altri +/-, import CSV, altro dispositivo):
                    # annullarlo ora darebbe un numero sbagliato, meglio dirlo chiaramente.
                    raise DomainError(
                        f"Annullamento non possibile: dopo questo movimento la giacenza è cambiata "
                        f"({mov['giacenza_dopo']} → {current} pz). Correggi con i pulsanti −/+",
                        409,
                    )
                restored = int(mov["giacenza_prima"])
                conn.execute(
                    "UPDATE prodotti SET giacenza = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (restored, pid),
                )
                conn.execute("DELETE FROM movimenti WHERE id = ?", (movement_id,))
                return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()

    def set_esposto(self, pid: int, esposto: bool) -> sqlite3.Row:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                if esposto:
                    cur = conn.execute(
                        "UPDATE prodotti SET esposto = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (pid,),
                    )
                else:
                    cur = conn.execute(
                        "UPDATE prodotti SET esposto = 0, tavolo = NULL, lato = NULL, posizione = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (pid,),
                    )
                if cur.rowcount == 0:
                    raise DomainError("Prodotto non trovato", 404)
                return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()

    def list_tavoli(self) -> list[dict[str, Any]]:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            rows = conn.execute("SELECT id, nome FROM tavoli ORDER BY id ASC").fetchall()
            return [{"id": int(r["id"]), "nome": str(r["nome"])} for r in rows]

    def update_tavoli(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                for it in items:
                    if not isinstance(it, dict):
                        continue  # prima un elemento non-oggetto faceva fallire tutto con un 500
                    try:
                        tid = int(it.get("id") or 0)
                    except (TypeError, ValueError):
                        continue
                    # Nome limitato: un nome lunghissimo deformava la mappa
                    nome = str(it.get("nome") or "").strip()[:TABLE_NAME_MAX]
                    if 1 <= tid <= 6 and nome:
                        conn.execute("UPDATE tavoli SET nome = ? WHERE id = ?", (nome, tid))
        return self.list_tavoli()

    def set_posizione(
        self,
        pid: int,
        tavolo: int | None,
        lato: str | None,
        posizione: int | None,
        resolution: str = "check",
    ) -> dict[str, Any]:
        self.db.ensure_initialized()
        if resolution not in ("check", "swap", "replace"):
            raise DomainError("Risoluzione conflitto non valida", 400)
        try:
            return self._set_posizione_tx(pid, tavolo, lato, posizione, resolution)
        except sqlite3.IntegrityError as exc:
            raise DomainError("Slot appena occupato da un altro prodotto: ricarica e riprova", 409) from exc

    def _set_posizione_tx(
        self,
        pid: int,
        tavolo: int | None,
        lato: str | None,
        posizione: int | None,
        resolution: str,
    ) -> dict[str, Any]:
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                prod = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                if not prod:
                    raise DomainError("Prodotto non trovato", 404)

                if tavolo is None:
                    conn.execute(
                        "UPDATE prodotti SET tavolo = NULL, lato = NULL, posizione = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (pid,),
                    )
                    updated = conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
                    return {"conflict": False, "rows": [updated]}

                if tavolo not in (1, 2, 3, 4, 5, 6) or lato not in ("interna", "esterna") or posizione not in range(1, 9):
                    raise DomainError("Posizione tavolo non valida", 400)

                occ = conn.execute(
                    f"SELECT {self.db.select_cols} FROM prodotti WHERE tavolo = ? AND lato = ? AND posizione = ? AND id != ?",
                    (tavolo, lato, posizione, pid),
                ).fetchone()

                if occ and resolution == "check":
                    return {
                        "conflict": True,
                        "occupant": {"id": int(occ["id"]), "titolo": str(occ["titolo"])},
                    }

                affected_ids = [pid]
                if occ:
                    occ_id = int(occ["id"])
                    affected_ids.append(occ_id)
                    # Libera prima lo slot attuale del prodotto: con l'indice univoco sugli slot
                    # l'occupante non può ricevere la vecchia posizione finché è ancora occupata.
                    conn.execute(
                        "UPDATE prodotti SET tavolo = NULL, lato = NULL, posizione = NULL WHERE id = ?",
                        (pid,),
                    )
                    if resolution == "swap":
                        old_t, old_l, old_p = prod["tavolo"], prod["lato"], prod["posizione"]
                        conn.execute(
                            "UPDATE prodotti SET tavolo = ?, lato = ?, posizione = ?, esposto = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            # Se il prodotto spostato non aveva una posizione, l'occupante resta
                            # esposto ma "da posizionare" (prima veniva segnato come non esposto).
                            (old_t, old_l, old_p, 1, occ_id),
                        )
                    else:
                        conn.execute(
                            "UPDATE prodotti SET tavolo = NULL, lato = NULL, posizione = NULL, esposto = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (occ_id,),
                        )

                conn.execute(
                    "UPDATE prodotti SET tavolo = ?, lato = ?, posizione = ?, esposto = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (tavolo, lato, posizione, pid),
                )
                rows = [
                    conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (i,)).fetchone()
                    for i in affected_ids
                ]
                return {"conflict": False, "rows": [r for r in rows if r]}

    def set_price(self, pid: int, prezzo: float | None) -> sqlite3.Row:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                cur = conn.execute(
                    f"UPDATE prodotti SET {self.db.price_column} = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (prezzo, pid),
                )
                if cur.rowcount == 0:
                    raise DomainError("Prodotto non trovato", 404)
                return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()

    def set_ean(self, pid: int, ean: str) -> sqlite3.Row:
        self.db.ensure_initialized()
        try:
            with DB_LOCK, self.db.connect() as conn:
                with conn:
                    cur = conn.execute(
                        "UPDATE prodotti SET ean = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (ean, pid),
                    )
                    if cur.rowcount == 0:
                        raise DomainError("Prodotto non trovato", 404)
                    return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()
        except sqlite3.IntegrityError as exc:
            raise DomainError("Questo EAN è già associato a un altro prodotto", 409) from exc

    def set_note(self, pid: int, note: str) -> sqlite3.Row:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                cur = conn.execute(
                    "UPDATE prodotti SET note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (note.strip(), pid),
                )
                if cur.rowcount == 0:
                    raise DomainError("Prodotto non trovato", 404)
                return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()

    def list_recent_movements(self, limit: int = 50) -> list[dict[str, Any]]:
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            # Solo la giornata locale corrente, con l'indicazione se l'Annulla è ancora possibile
            # (stesse regole di undo_movement: niente creazioni, giacenza non cambiata dopo).
            rows = conn.execute(
                """
                SELECT m.id, m.prodotto_id, m.titolo_snapshot, m.delta, m.giacenza_prima, m.giacenza_dopo,
                       m.motivo, strftime('%H:%M', m.created_at, 'localtime') AS ora,
                       CASE WHEN m.motivo != 'creazione' AND p.id IS NOT NULL AND p.giacenza = m.giacenza_dopo
                            THEN 1 ELSE 0 END AS annullabile
                  FROM movimenti AS m
                  LEFT JOIN prodotti AS p ON p.id = m.prodotto_id
                 WHERE date(m.created_at, 'localtime') = date('now', 'localtime')
                 ORDER BY m.id DESC
                 LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_today_sales_rows(self) -> list[dict[str, Any]]:
        """Prodotti con vendite nette (somma dei movimenti negativa) nella giornata locale corrente.

        Conta solo i movimenti di oggi (ora locale): se la giornata precedente non è stata chiusa
        i suoi movimenti non finiscono nel report. Niente più fallback su giacenza_base, che con
        giornate non chiuse o import CSV produceva numeri falsati.
        """
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT {self.db.cols("p")},
                       -SUM(m.delta) AS qty_venduta
                  FROM movimenti m
                  JOIN prodotti p ON p.id = m.prodotto_id
                 WHERE m.motivo != 'creazione'
                   AND date(m.created_at, 'localtime') = date('now', 'localtime')
                 GROUP BY p.id
                HAVING SUM(m.delta) < 0
                 ORDER BY p.titolo ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def count_previous_days_movements(self) -> int:
        """Movimenti registrati prima di oggi (giornata precedente non chiusa)."""
        self.db.ensure_initialized()
        with DB_LOCK, self.db.connect() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM movimenti WHERE date(created_at, 'localtime') < date('now', 'localtime')"
                ).fetchone()[0]
            )


db = Database(SETTINGS.db_path, SETTINGS.backup_dir)
products_repo = ProductRepository(db)
