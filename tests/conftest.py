import os
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import load_env
from scripts.migrate import run_migrations

DEFAULT_TEST_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/synq_pilot"

TEST_TOKENS = {
    "ALDER_FEED_TOKEN": "test-alder-feed-token",
    "BIRCH_FEED_TOKEN": "test-birch-feed-token",
    "ALDER_OPS_TOKEN": "test-alder-ops-token",
    "ALDER_FINANCE_TOKEN": "test-alder-finance-token",
    "BIRCH_OPS_TOKEN": "test-birch-ops-token",
    "BIRCH_FINANCE_TOKEN": "test-birch-finance-token",
}


def _configure_test_env() -> str:
    load_env()
    test_db_url = os.getenv("TEST_DATABASE_URL") or DEFAULT_TEST_DATABASE_URL
    # Always point runtime and migration URLs to TEST_DATABASE_URL so tests never touch production.
    os.environ["DATABASE_URL"] = test_db_url
    os.environ["DATABASE_URL_DIRECT"] = test_db_url
    os.environ["DATABASE_URL_UNPOOLED"] = test_db_url
    for key, default_val in TEST_TOKENS.items():
        os.environ.setdefault(key, default_val)
    return test_db_url


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = _configure_test_env()
    run_migrations()
    return url


@pytest.fixture(autouse=True)
def clean_tables(test_db_url: str) -> None:
    with psycopg.connect(test_db_url) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("TRUNCATE TABLE events, documents RESTART IDENTITY;")


@pytest.fixture()
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


@pytest.fixture()
def tokens() -> dict[str, str]:
    return {
        "alder_feed": os.environ["ALDER_FEED_TOKEN"],
        "birch_feed": os.environ["BIRCH_FEED_TOKEN"],
        "alder_ops": os.environ["ALDER_OPS_TOKEN"],
        "alder_finance": os.environ["ALDER_FINANCE_TOKEN"],
        "birch_ops": os.environ["BIRCH_OPS_TOKEN"],
        "birch_finance": os.environ["BIRCH_FINANCE_TOKEN"],
    }
