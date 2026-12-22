from __future__ import annotations

import os
import secrets
import socket
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_STATIC_DIR = ROOT_DIR / "frontend" / "dist"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader using stdlib so existing env vars always win."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _generate_instance_id() -> str:
    host = socket.gethostname()[:12]
    return f"{host}-{os.getpid()}-{secrets.token_hex(3)}"


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret: str
    admin_email: str
    admin_password: str
    gemini_api_key: str
    groq_api_key: str
    openrouter_api_key: str
    openrouter_model: str
    redis_url: str
    ball_interval: float
    web_concurrency: int
    static_dir: Path
    instance_id: str


def load_settings() -> Settings:
    _load_dotenv(ROOT_DIR / ".env")
    static_env = os.environ.get("STATIC_DIR", "").strip()
    static_dir = Path(static_env) if static_env else DEFAULT_STATIC_DIR

    return Settings(
        database_url=os.environ.get("DATABASE_URL", "").strip(),
        jwt_secret=os.environ.get("JWT_SECRET", "").strip(),
        admin_email=os.environ.get("ADMIN_EMAIL", "").strip().lower(),
        admin_password=os.environ.get("ADMIN_PASSWORD", ""),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        groq_api_key=os.environ.get("GROQ_API_KEY", "").strip(),
        openrouter_api_key=os.environ.get("OPENROUTER_API_KEY", "").strip(),
        openrouter_model=os.environ.get("OPENROUTER_MODEL", "").strip() or "openrouter/free",
        redis_url=os.environ.get("REDIS_URL", "").strip(),
        ball_interval=float(os.environ.get("BALL_INTERVAL", "2.5")),
        web_concurrency=max(1, int(os.environ.get("WEB_CONCURRENCY", "1"))),
        static_dir=static_dir,
        instance_id=os.environ.get("INSTANCE_ID", "").strip() or _generate_instance_id(),
    )
