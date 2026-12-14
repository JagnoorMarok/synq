import sys
from pathlib import Path

import psycopg

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import get_migration_database_url


def run_migrations(migrations_dir: Path | None = None) -> list[str]:
    mig_dir = migrations_dir or (ROOT_DIR / "migrations")
    sql_files = sorted(mig_dir.glob("*.sql"), key=lambda p: p.name)
    applied: list[str] = []

    with psycopg.connect(get_migration_database_url()) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        filename TEXT PRIMARY KEY,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )
                    """
                )

        for path in sql_files:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT 1 FROM schema_migrations WHERE filename = %s",
                        (path.name,),
                    )
                    if cur.fetchone() is not None:
                        print(f"skip: {path.name}")
                        continue

                    sql = path.read_text(encoding="utf-8")
                    cur.execute(sql)
                    cur.execute(
                        "INSERT INTO schema_migrations (filename) VALUES (%s)",
                        (path.name,),
                    )
                    applied.append(path.name)
                    print(f"applied: {path.name}")

    return applied


if __name__ == "__main__":
    run_migrations()
