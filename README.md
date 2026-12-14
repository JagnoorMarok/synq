# Synq Procurement Payment Terms Service

A minimal Python REST API backed by Neon PostgreSQL (using FastAPI and `psycopg` v3 with raw SQL) that ingests out-of-order, duplicate-prone supplier document events and answers procurement payment-terms questions with exact citations.

## Architecture Overview

- **API (`app/main.py`, `app/events.py`, `app/answers.py`)**:
  - `GET /healthz`: Executes `SELECT 1` against Postgres to verify database connectivity.
  - `POST /events`: Authenticated feed ingestion (`alder_feed`, `birch_feed`). Validates payloads strictly, hashes canonical JSON for idempotent retries, serializes concurrent writes per `(company_id, event_id)` and `(company_id, document_id)` with `pg_advisory_xact_lock`, records `events` (`applied`, `stale`, `duplicate_revision`), and atomically updates `documents` to the highest revision.
  - `POST /answers`: Authenticated reader query (`operations`, `finance`). Supports `"What are the payment terms?"` (case/whitespace-insensitive) with case-insensitive exact supplier matching, strict company and visibility isolation, non-fallback on withdrawn/restricted latest revisions, and exact line matching (`Payment terms: net N days.`).
- **Database & Migrations (`migrations/001_init.sql`, `scripts/migrate.py`)**:
  - Versioned SQL migrations tracked in `schema_migrations`, each applied inside its own transaction.
  - `events` stores the append-only audit log with `UNIQUE (company_id, event_id)` and partial unique index `uq_events_canonical_rev` on `(company_id, document_id, revision) WHERE status IN ('applied', 'stale')`.
  - `documents` stores the materialized latest state per `(company_id, document_id)`.

## Project Layout

```text
app/
  __init__.py
  answers.py        # POST /answers
  auth.py           # Bearer token -> Identity(name, company_id, role)
  config.py         # .env.local / .env / OS env loading
  events.py         # POST /events
  main.py           # FastAPI app & GET /healthz
fixtures/
  events.jsonl      # Synthetic fixture feed
migrations/
  001_init.sql      # Initial schema
scripts/
  migrate.py        # Ordered SQL migration runner
  replay.py         # JSONL fixture replay CLI
tests/
  conftest.py       # Isolated test DB setup & table truncation
  test_api.py       # Functional, isolation, and validation tests
  test_concurrency.py
Dockerfile
docker-compose.yml
OPERATIONS.md
requirements.txt
```

## Database Connections & Transaction Design

- **Migrations (`DATABASE_URL_DIRECT` / `DATABASE_URL_UNPOOLED`)**: `scripts/migrate.py` uses a direct, unpooled connection to Neon so DDL statements and migration transactions do not contend with transaction-mode poolers.
- **Runtime API (`DATABASE_URL`)**: The FastAPI service uses the Neon pooled connection string (`-pooler` in transaction pooling mode).
- **No Session State**: Every request opens a short-lived connection and wraps its work in a single `with conn.transaction():` block. Concurrency control relies on transaction-scoped advisory locks (`pg_advisory_xact_lock`), which are automatically released when the transaction commits or rolls back—making the design safe with Neon transaction-mode pooling.

## Secrets Management

Secrets (`DATABASE_URL`, `DATABASE_URL_DIRECT`, and the six Bearer tokens) are supplied strictly via environment variables (or untracked `.env.local` / `.env` files). See `.env.example` for required keys. Never commit real connection strings or tokens to source control, logs, or documentation.

## Local Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Populate `.env.local` (copied from `.env.example`) with your Neon URLs and demo tokens, then run migrations and start the API:

```powershell
.\.venv\Scripts\python.exe scripts/migrate.py
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

## Docker Compose (Local Postgres)

```bash
docker compose up --build
```

The app will be available at `http://127.0.0.1:8080` after `db` passes its `pg_isready` health check and `scripts/migrate.py` completes.

## Fixture Replay

With the API running:

```powershell
.\.venv\Scripts\python.exe scripts/replay.py --base-url http://127.0.0.1:8000 --file fixtures/events.jsonl
```

For Docker Compose on port `8080`, pass `--base-url http://127.0.0.1:8080`. The script continues past the expected `409` on the final Alder conflicting event.

## Example CLI Requests

```bash
# Health check
curl -s http://127.0.0.1:8000/healthz

# Ingest an event (replace <ALDER_FEED_TOKEN>)
curl -s -X POST http://127.0.0.1:8000/events \
  -H "Authorization: Bearer <ALDER_FEED_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"event_id":"demo-1","document_id":"doc-1","revision":1,"operation":"upsert","supplier":"Kite Bearings","visibility":"operations","excerpt":"Payment terms: net 30 days."}'

# Query payment terms as Finance (replace <ALDER_FINANCE_TOKEN>)
curl -s -X POST http://127.0.0.1:8000/answers \
  -H "Authorization: Bearer <ALDER_FINANCE_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"supplier":"Kite Bearings","question":"What are the payment terms?"}'
```

## Running Tests

Tests read `TEST_DATABASE_URL` (defaulting to `postgresql://postgres:postgres@localhost:5432/synq_pilot`, never falling back to `DATABASE_URL`).

```powershell
.\.venv\Scripts\pytest.exe -s -v
```

## Halting or Rolling Back a Bad Release Safely

1. **Stop bad traffic without losing ingested events**: Roll back the container image/deployment to the previous known-good tag, or temporarily rotate/unset the affected `*_FEED_TOKEN` environment variable to reject upstream writes with `401` while keeping `GET /answers` online.
2. **Preserve `events` history**: Never run destructive `DROP`/`TRUNCATE` rollbacks against production. Schema changes should use additive, forward-only migrations (`002_...sql`), and if a bad release wrote corrupt `documents` state while `events` stayed intact, `documents` can be deterministically recomputed from `events` (`status = 'applied'`).
3. **Neon Branching**: Rehearse migrations on a disposable Neon branch (e.g., `migration-rehearsal`) before running `scripts/migrate.py` against `production`.
