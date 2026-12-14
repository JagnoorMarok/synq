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

## 4. Live Render Deployment Smoke Check

Target Base URL: `https://synq-olvk.onrender.com`

### `/healthz` Smoke Check
```text
GET https://synq-olvk.onrender.com/healthz -> 200 {"status":"ok"}
```

### Fixture Replay (`scripts/replay.py`)
```text
> .\.venv\Scripts\python.exe scripts/replay.py --base-url https://synq-olvk.onrender.com --file fixtures/events.jsonl
line=1 feed=alder_feed event_id=evt-001 status=200 body={"status":"applied","event_id":"evt-001"}
line=2 feed=birch_feed event_id=evt-001 status=200 body={"status":"applied","event_id":"evt-001"}
line=3 feed=alder_feed event_id=evt-002 status=200 body={"status":"applied","event_id":"evt-002"}
line=4 feed=alder_feed event_id=evt-003 status=200 body={"status":"stale","event_id":"evt-003"}
line=5 feed=alder_feed event_id=evt-002 status=200 body={"status":"retry","event_id":"evt-002"}
line=6 feed=alder_feed event_id=evt-004 status=200 body={"status":"duplicate_revision","event_id":"evt-004"}
line=7 feed=alder_feed event_id=evt-005 status=200 body={"status":"applied","event_id":"evt-005"}
line=8 feed=alder_feed event_id=evt-006 status=200 body={"status":"applied","event_id":"evt-006"}
line=9 feed=alder_feed event_id=evt-007 status=200 body={"status":"stale","event_id":"evt-007"}
line=10 feed=alder_feed event_id=evt-008 status=200 body={"status":"applied","event_id":"evt-008"}
line=11 feed=alder_feed event_id=evt-009 status=200 body={"status":"applied","event_id":"evt-009"}
line=12 feed=alder_feed event_id=evt-010 status=409 body={"detail":"Conflicting business fields for existing revision"}
```

### `/answers` Verification
```text
alder_ops Kite Bearings: 200 {"status":"answered","net_days":30,"citations":[{"document_id":"terms-02","revision":1,"line":"Payment terms: net 30 days."}]}
alder_finance Kite Bearings: 200 {"status":"conflicting_evidence","citations":[{"document_id":"terms-01","revision":3,"line":"Payment terms: net 45 days."},{"document_id":"terms-02","revision":1,"line":"Payment terms: net 30 days."}]}
birch_ops Kite Bearings: 200 {"status":"answered","net_days":90,"citations":[{"document_id":"terms-01","revision":1,"line":"Payment terms: net 90 days."}]}
alder_ops Finch Metals: 200 {"status":"insufficient_evidence","citations":[]}
alder_ops Cedar Components: 200 {"status":"insufficient_evidence","citations":[]}
alder_ops Wren Plastics: 200 {"status":"insufficient_evidence","citations":[]}
alder_finance Wren Plastics: 200 {"status":"answered","net_days":75,"citations":[{"document_id":"terms-05","revision":2,"line":"Payment terms: net 75 days."}]}
```
