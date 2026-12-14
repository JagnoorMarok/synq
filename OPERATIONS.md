# Operations Runbook

## 1. Checking Readiness

- **Application health**: Call `GET /healthz`. A `200 {"status": "ok"}` confirms the API process is up and can execute `SELECT 1` against `DATABASE_URL`. A `503` indicates database connectivity or pooler failure.
- **Neon compute status**: Verify the target Neon branch (`production`) and its read-write compute endpoint are `ready`/`active` in the Neon Console or via Neon CLI/MCP.
- **Migration state**: Check `schema_migrations` using `DATABASE_URL_DIRECT`:
  ```sql
  SELECT filename, applied_at FROM schema_migrations ORDER BY filename;
  ```

## 2. Diagnosing Repeated `4xx` / `5xx` Errors After a Deploy

- **Check application logs safely**: Inspect HTTP status codes and exception tracebacks in container/stdout logs. The service intentionally does not log request headers, Bearer tokens, document excerpts, or restricted records.
- **Repeated `401` / `403`**: Verify environment variables for the six Bearer tokens (`ALDER_*`, `BIRCH_*`) are populated in the new deployment and callers are using feed tokens for `/events` and reader tokens for `/answers`.
- **Repeated `409` on `/events`**: Indicates either the same `event_id` is being resent with a modified payload, or a new `event_id` is reusing an existing `(company_id, document_id, revision)` with different business fields. Inspect `events` status distribution without dumping sensitive excerpts:
  ```sql
  SELECT company_id, status, COUNT(*)
  FROM events
  GROUP BY company_id, status
  ORDER BY company_id, status;
  ```
- **Repeated `503` / `500`**: Verify `DATABASE_URL` points to the Neon `-pooler` endpoint, SSL is enabled, and no session-level Postgres settings are required.

## 3. Helping a Procurement User Verify an Answer

When a user asks why `/answers` returned `answered`, `conflicting_evidence`, or `insufficient_evidence`:

1. **Confirm company & role**: Check whether the user is querying as `operations` or `finance` for `alder` or `birch`.
2. **Inspect latest `documents` state for the supplier** (case-insensitive trimmed match):
   ```sql
   SELECT document_id, latest_revision, is_withdrawn, visibility, updated_at
   FROM documents
   WHERE company_id = 'alder'
     AND LOWER(TRIM(supplier)) = LOWER(TRIM('Kite Bearings'))
   ORDER BY document_id;
   ```
3. **Explain the result**:
   - `is_withdrawn = TRUE`: The latest revision withdrew the document; `/answers` never falls back to older revisions.
   - `visibility = 'finance'` when queried by an `operations` user: Restricted from Operations; again, no fallback to older revisions.
   - `insufficient_evidence`: No visible, non-withdrawn latest document contains an exact `Payment terms: net N days.` line.
   - `conflicting_evidence`: Two or more visible, non-withdrawn documents (or lines) specify different `N` values; inspect the returned `citations` (`document_id`, `revision`, `line`) to identify which upstream document needs an updated revision.

## 4. Known Gaps & Next Priority

- **Known gaps**:
  - Static environment-variable Bearer tokens (no per-token expiration, rotation table, or KMS integration).
  - Strict regex-only matching (`^Payment terms: net ([1-9]\d*) days\.$`) with no fuzzy or multi-format extraction.
  - No per-token rate limiting or connection pooling (`psycopg_pool`)—each request opens a short-lived connection.
- **Next priority**: Introduce `psycopg_pool.ConnectionPool` with bounded pool size and statement timeouts, plus structured JSON request logging (request ID, route, company, status, latency) while continuing to redact tokens and document content.

## 5. Implementation Decision & Key Test

- **Implementation decision**: Acquire two transaction-scoped advisory locks in deterministic order (`pg_advisory_xact_lock(hashtextextended(company_id || ':evt:' || event_id, 0))` then `pg_advisory_xact_lock(hashtextextended(company_id || ':doc:' || document_id, 0))`) inside `with conn.transaction():` before reading `events` or `documents`. Because `evt` locks and `doc` locks live in disjoint keyspaces and are always acquired in `evt -> doc` order, concurrent requests for the same `event_id` or `document_id` serialize cleanly without deadlocks or session-level lock leakage under Neon transaction pooling.
- **Test that catches a subtle mistake**: `test_payment_terms_matching_conflicts_and_validation` (rejecting `withdraw` payloads that include `"supplier": null` and rejecting boolean `revision: true`) alongside `test_duplicate_revision_and_stale_revision_conflict` (enforcing `409` when a new `event_id` reuses an already-stale revision with different business fields). Without explicit key-presence checks and the partial unique index `uq_events_canonical_rev`, a naive Pydantic model would coerce `True` to `1`, accept `null` keys on `withdraw`, or silently ignore conflicting stale revisions.
