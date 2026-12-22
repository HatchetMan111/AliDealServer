"""Konfiguration aus Umgebungsvariablen (LXC) und Tests."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    secret_key_path: Path
    admin_user: str
    admin_password: str
    port: int
    scheduler_enabled: bool
    testing: bool = False


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("ALIDEALS_DATA_DIR", "/var/lib/alideals"))
    db_path = Path(os.environ.get("ALIDEALS_DB_PATH", str(data_dir / "alideals.db")))
    secret_key_path = Path(
        os.environ.get("ALIDEALS_SECRET_KEY_PATH", str(data_dir / "secret.key"))
    )
    return Settings(
        data_dir=data_dir,
        db_path=db_path,
        secret_key_path=secret_key_path,
        admin_user=os.environ.get("ALIDEALS_ADMIN_USER", "admin"),
        admin_password=os.environ.get("ALIDEALS_ADMIN_PASSWORD", ""),
        port=int(os.environ.get("ALIDEALS_PORT", "8796")),
        scheduler_enabled=_env_bool("ALIDEALS_SCHEDULER_ENABLED", True),
        testing=_env_bool("ALIDEALS_TESTING", False),
    )
