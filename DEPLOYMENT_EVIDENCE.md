# Deployment & Verification Evidence

## 1. Migration Rehearsal (`migration-rehearsal` Neon Branch)

Branch: `migration-rehearsal` (`br-morning-hall-bib5s999`), reset to empty (`DROP TABLE IF EXISTS events, documents, schema_migrations;`), then migrated using `DATABASE_URL_DIRECT` (unpooled):

```text
> .\.venv\Scripts\python.exe scripts/migrate.py
applied: 001_init.sql

> .\.venv\Scripts\python.exe scripts/migrate.py
skip: 001_init.sql
```

## 2. Production Branch Readiness (`production` Neon Branch)

Branch: `production` (`br-calm-haze-bim7bt4v`):
- `001_init.sql` applied in `schema_migrations` (`migrations_count = 1`).
- `events` and `documents` truncated (`events_count = 0`, `documents_count = 0`), ready for live deployment replay.

## 3. Automated Test & Concurrency Verification (`pytest -s -v`)

Executed against the disposable `migration-rehearsal` Neon branch (`TEST_DATABASE_URL` via `-pooler`):

```text
tests/test_api.py::test_withdrawal_stale_upsert_and_restore PASSED
tests/test_api.py::test_retry_with_reordered_keys_and_conflict PASSED
tests/test_api.py::test_duplicate_revision_and_stale_revision_conflict PASSED
tests/test_api.py::test_company_and_role_isolation PASSED
tests/test_api.py::test_payment_terms_matching_conflicts_and_validation PASSED
tests/test_concurrency.py::test_concurrent_requests_preserve_order_and_dedup
Concurrency burst status counts: {'applied': 1, 'duplicate_revision': 1, 'stale': 3, 'retry': 2, '409': 1}
Final documents row: (5, False, 'Kite Bearings', 'operations', 'Payment terms: net 45 days.')
PASSED

6 passed, 1 warning in 51.59s
```

## 4. Live Render Deployment Smoke Check (Pending)

Target Base URL: `https://<render-service>.onrender.com`

### `/healthz` Smoke Check
```text
# Paste curl -s https://<render-service>.onrender.com/healthz output here
```

### Fixture Replay (`scripts/replay.py`)
```text
# Paste python scripts/replay.py --base-url https://<render-service>.onrender.com --file fixtures/events.jsonl output here
```

### `/answers` Verification
```text
# Paste curl -s -X POST https://<render-service>.onrender.com/answers ... outputs here
```
