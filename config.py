from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        cleaned = val.strip().strip('"').strip("'")
        if cleaned:
            os.environ.setdefault(key.strip(), cleaned)


_load_dotenv(BASE_DIR / ".env")

_log = logging.getLogger("droid-wms.config")
_EPHEMERAL_SECRET = secrets.token_hex(32)
if not os.getenv("SECRET_KEY"):
    _log.warning("SECRET_KEY assente nel .env: uso una chiave temporanea, le sessioni scadono al riavvio")


def _hash_from_env(hash_key: str, plain_key: str) -> str:
    """Hash dal .env; in alternativa (sviluppo) la versione in chiaro, hashata al volo."""
    stored = os.getenv(hash_key)
    if stored:
        return stored
    plain = os.getenv(plain_key)
    if plain:
        return generate_password_hash(plain)
    _log.warning("%s assente nel .env: funzione disabilitata finché non viene configurato", hash_key)
    return ""


@dataclass(frozen=True)
class Settings:
    app_title: str = "droid-wms"
    version: str = "6.2.0"
    # Intestazione del report: dati personali, quindi solo in .env (mai nel codice)
    promoter_name: str = os.getenv("PROMOTER_NAME", "")
    store_name: str = os.getenv("STORE_NAME", "")
    shift_hours: str = os.getenv("SHIFT_HOURS", "")
    base_dir: Path = BASE_DIR
    static_dir: Path = BASE_DIR / "static"
    db_path: Path = Path(os.getenv("DB_PATH") or str(BASE_DIR / "inventario.db"))
    backup_dir: Path = Path(os.getenv("BACKUP_DIR") or str(BASE_DIR / "backups"))
    # Nessun valore di ripiego pubblico: senza .env la chiave è casuale (sessioni valide fino al
    # riavvio) e senza hash il login / la chiusura giornata restano disabilitati.
    secret_key: str = os.getenv("SECRET_KEY") or _EPHEMERAL_SECRET
    app_password_hash: str = _hash_from_env("APP_PASSWORD_HASH", "APP_PASSWORD")
    close_pin_hash: str = _hash_from_env("CLOSE_PIN_HASH", "CLOSE_PIN")
    session_cookie_name: str = "droid_wms_session"
    session_epoch_file: Path = BASE_DIR / ".session_epoch"
    remember_max_age: int = 60 * 60 * 24 * 3650


@dataclass(frozen=True)
class TargetCatalogRules:
    lenovo_tablet_tokens: tuple[str, ...] = (
        "418737", "198155121869", "zaeg0015it", "tb520fu",
        "416146", "198153749089", "zae40020se", "tb373fu",
        "548160", "198158756044", "zag60259se", "tb710fu",
    )


SETTINGS = Settings()
TARGET_RULES = TargetCatalogRules()
