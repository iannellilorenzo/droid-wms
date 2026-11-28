from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from config import SETTINGS

DB_LOCK = threading.RLock()


class Database:
    def __init__(self, db_path: Path, backup_dir: Path) -> None:
        self.db_path = db_path
        self.backup_dir = backup_dir
        self._price_col = "prezzo"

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
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
                cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(prodotti)").fetchall()
                }
                if "prezzo_eur" in cols and "prezzo" not in cols:
                    self._price_col = "prezzo_eur"
                elif "prezzo" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN prezzo REAL")
                    self._price_col = "prezzo"

                if "giacenza_base" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN giacenza_base INTEGER NOT NULL DEFAULT 0")
                    conn.execute("UPDATE prodotti SET giacenza_base = giacenza")
                if "esposto" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN esposto INTEGER NOT NULL DEFAULT 0")
                if "specifiche" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN specifiche TEXT NOT NULL DEFAULT '{}'")
                if "updated_at" not in cols:
                    conn.execute("ALTER TABLE prodotti ADD COLUMN updated_at TEXT DEFAULT CURRENT_TIMESTAMP")

                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_esposto ON prodotti(esposto)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_codice_mw ON prodotti(codice_mw)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_prodotti_ean ON prodotti(ean)")

    @property
    def select_cols(self) -> str:
        return (
            f"id, codice_mw, ean, titolo, specifiche, {self._price_col} AS prezzo, "
            "giacenza, giacenza_base, esposto, created_at, updated_at"
        )

    @property
    def price_column(self) -> str:
        return self._price_col

    def create_backup(self, prefix: str = "inventario") -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        with DB_LOCK, self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = self.backup_dir / f"{prefix}_{stamp}.db"
        shutil.copy2(self.db_path, dest)

        backups = sorted(self.backup_dir.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_file in backups[30:]:
            old_file.unlink(missing_ok=True)
        return dest

    def close_day_and_reset(self) -> Path:
        backup_file = self.create_backup(prefix="chiusura")
        with DB_LOCK, self.connect() as conn:
            with conn:
                conn.execute("DELETE FROM prodotti WHERE giacenza <= 0")
                conn.execute("UPDATE prodotti SET giacenza_base = giacenza, updated_at = CURRENT_TIMESTAMP")
        with DB_LOCK, self.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return backup_file


db = Database(SETTINGS.db_path, SETTINGS.backup_dir)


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
