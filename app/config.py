import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env() -> None:
    """Load .env.local then .env without overriding existing OS environment variables."""
    load_dotenv(BASE_DIR / ".env.local", override=False)
    load_dotenv(BASE_DIR / ".env", override=False)


def get_runtime_database_url() -> str:
    """Return the pooled runtime database URL from environment variables."""
    load_env()
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def get_migration_database_url() -> str:
    """Return the direct (unpooled) database URL for running migrations."""
    load_env()
    url = os.getenv("DATABASE_URL_DIRECT") or os.getenv("DATABASE_URL_UNPOOLED")
    if not url:
        raise RuntimeError("DATABASE_URL_DIRECT or DATABASE_URL_UNPOOLED is not set")
    return url
