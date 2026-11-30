"""Configuration for Boule (IdeaBoard V1.2.1)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class Settings:
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("BOULE_DATA_DIR", "./data")).resolve()
    )
    host: str = field(default_factory=lambda: os.environ.get("BOULE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("BOULE_PORT", "8765")))
    owner_password: str | None = field(
        default_factory=lambda: os.environ.get("BOULE_OWNER_PASSWORD") or None
    )
    owner_username: str = field(
        default_factory=lambda: os.environ.get("BOULE_OWNER_USERNAME", "owner")
    )
    public_base_url: str | None = field(
        default_factory=lambda: (os.environ.get("BOULE_PUBLIC_URL") or "").rstrip("/") or None
    )
    secure_cookies: bool = field(
        default_factory=lambda: _env_bool("BOULE_SECURE_COOKIES", False)
    )
    session_ttl_hours: int = field(
        default_factory=lambda: int(os.environ.get("BOULE_SESSION_TTL_HOURS", "168"))
    )
    allowed_hosts: list[str] = field(
        default_factory=lambda: _env_list(
            "BOULE_ALLOWED_HOSTS",
            ["127.0.0.1:*", "localhost:*", "[::1]:*", "127.0.0.1", "localhost"],
        )
    )
    allowed_origins: list[str] = field(
        default_factory=lambda: _env_list(
            "BOULE_ALLOWED_ORIGINS",
            ["http://127.0.0.1:*", "http://localhost:*", "https://localhost:*"],
        )
    )
    max_upload_bytes: int = field(
        default_factory=lambda: int(
            os.environ.get("BOULE_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024))
        )
    )
    max_total_storage_bytes: int = field(
        default_factory=lambda: int(
            os.environ.get("BOULE_MAX_TOTAL_STORAGE_BYTES", str(2 * 1024 * 1024 * 1024))
        )
    )
    mcp_max_upload_bytes: int = field(
        default_factory=lambda: int(
            os.environ.get("BOULE_MCP_MAX_UPLOAD_BYTES", str(2 * 1024 * 1024))
        )
    )
    sqlite_busy_timeout_ms: int = field(
        default_factory=lambda: int(os.environ.get("BOULE_SQLITE_BUSY_TIMEOUT_MS", "5000"))
    )
    cleanup_interval_seconds: int = field(
        default_factory=lambda: int(os.environ.get("BOULE_CLEANUP_INTERVAL_SECONDS", "3600"))
    )
    static_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get(
                "BOULE_STATIC_DIR",
                str(Path(__file__).resolve().parent.parent / "frontend" / "dist"),
            )
        ).resolve()
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "boule.db"

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)


_config: Settings | None = None


def get_config() -> Settings:
    global _config
    if _config is None:
        _config = Settings()
        _config.ensure_dirs()
    return _config


def set_config(cfg: Settings) -> None:
    global _config
    cfg.ensure_dirs()
    _config = cfg
