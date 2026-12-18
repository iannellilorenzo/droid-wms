from __future__ import annotations

import json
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
# Solo i backup automatici (<prefisso>_AAAAMMGG_HHMMSS[_n].db) partecipano alla rotazione:
# quelli manuali o pre-migrazione (es. inventario_PRE_V610_..., pre_vincoli_...) non vengono mai cancellati.
ROTATING_BACKUP_RE = re.compile(r"^(?:auto|chiusura|inventario)_\d{8}_\d{6}(?:_\d+)?\.db$")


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

    @property
    def select_cols(self) -> str:
        return (
            f"id, codice_mw, ean, titolo, specifiche, {self._price_col} AS prezzo, "
            "giacenza, giacenza_base, esposto, tavolo, lato, posizione, note, updated_at"
        )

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
        if not self._initialized:
            self.init_schema()
            self._initialized = True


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
            raise DomainError("Codice PIM o EAN già presente in inventario", 409) from exc

    def delete(self, pid: int) -> None:
        with DB_LOCK, self.db.connect() as conn:
            with conn:
                cur = conn.execute("DELETE FROM prodotti WHERE id = ?", (pid,))
                if cur.rowcount == 0:
                    raise DomainError("Prodotto non trovato", 404)

    def adjust_quantity(self, pid: int, delta: int, motivo: str = "manuale") -> tuple[sqlite3.Row, int | None]:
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

                restored = max(0, int(prod["giacenza"] or 0) - int(mov["delta"]))
                conn.execute(
                    "UPDATE prodotti SET giacenza = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (restored, pid),
                )
                conn.execute("DELETE FROM movimenti WHERE id = ?", (movement_id,))
                return conn.execute(f"SELECT {self.db.select_cols} FROM prodotti WHERE id = ?", (pid,)).fetchone()

    def set_esposto(self, pid: int, esposto: bool) -> sqlite3.Row:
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
                    tid = int(it.get("id") or 0)
                    nome = str(it.get("nome") or "").strip()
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
                    if resolution == "swap":
                        old_t, old_l, old_p = prod["tavolo"], prod["lato"], prod["posizione"]
                        conn.execute(
                            "UPDATE prodotti SET tavolo = ?, lato = ?, posizione = ?, esposto = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (old_t, old_l, old_p, 1 if old_t is not None else 0, occ_id),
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
        with DB_LOCK, self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, prodotto_id, titolo_snapshot, delta, giacenza_prima, giacenza_dopo, motivo,
                       strftime('%H:%M', created_at, 'localtime') AS ora
                  FROM movimenti
                 ORDER BY id DESC
                 LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_today_sales_rows(self) -> list[dict[str, Any]]:
        """Restituisce i prodotti con vendite nette positive nella giornata corrente."""
        with DB_LOCK, self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT p.{self.db.select_cols},
                       ABS(SUM(m.delta)) AS qty_venduta
                  FROM movimenti m
                  JOIN prodotti p ON p.id = m.prodotto_id
                 WHERE m.motivo != 'creazione'
                 GROUP BY p.id
                HAVING SUM(m.delta) < 0
                 ORDER BY p.titolo ASC
                """
            ).fetchall()
            if rows:
                return [dict(r) for r in rows]

            # Fallback se la giacenza è stata ridotta direttamente rispetto a giacenza_base
            fallback = conn.execute(
                f"""
                SELECT {self.db.select_cols},
                       (giacenza_base - giacenza) AS qty_venduta
                  FROM prodotti
                 WHERE giacenza_base > giacenza
                 ORDER BY titolo ASC
                """
            ).fetchall()
            return [dict(r) for r in fallback]


db = Database(SETTINGS.db_path, SETTINGS.backup_dir)
products_repo = ProductRepository(db)
