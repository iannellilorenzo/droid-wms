from __future__ import annotations

import os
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
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    app_title: str = "droid-wms"
    version: str = "4.0.0"
    base_dir: Path = BASE_DIR
    static_dir: Path = BASE_DIR / "static"
    db_path: Path = Path(os.getenv("DB_PATH", str(BASE_DIR / "inventario.db")))
    backup_dir: Path = Path(os.getenv("BACKUP_DIR", str(BASE_DIR / "backups")))
    secret_key: str = os.getenv("SECRET_KEY", "droid-wms-local-secret-change-me-2026")
    app_password_hash: str = os.getenv(
        "APP_PASSWORD_HASH",
        generate_password_hash(os.getenv("APP_PASSWORD", "mediaworld")),
    )
    close_pin_hash: str = os.getenv(
        "CLOSE_PIN_HASH",
        generate_password_hash(os.getenv("CLOSE_PIN", "1979")),
    )
    session_cookie_name: str = "droid_wms_session"
    session_max_age: int = 60 * 60 * 24 * 30  # 30 giorni


@dataclass(frozen=True)
class TargetCatalogRules:
    lenovo_tablet_tokens: tuple[str, ...] = (
        # Yoga Tab Plus
        "418737", "198155121869", "zaeg0015it", "tb520fu",
        # Lenovo Idea Tab Pro
        "416146", "198153749089", "zae40020se", "tb373fu",
        # Yoga Tab
        "548160", "198158756044", "zag60259se", "tb710fu",
    )


SETTINGS = Settings()
TARGET_RULES = TargetCatalogRules()
