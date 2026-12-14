import hashlib
import json
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import Identity, require_feed
from app.config import get_runtime_database_url

router = APIRouter()

_UPSERT_KEYS = frozenset({
    "event_id",
    "document_id",
    "revision",
    "operation",
    "supplier",
    "visibility",
    "excerpt",
})
_WITHDRAW_KEYS = frozenset({"event_id", "document_id", "revision", "operation"})


def _is_nonempty_str(val: Any) -> bool:
    return type(val) is str and len(val.strip()) > 0


def _validate_event(raw_body: Any) -> dict[str, Any]:
    if type(raw_body) is not dict:
        raise HTTPException(status_code=422, detail="Request body must be a JSON object")

    operation = raw_body.get("operation")
    if operation not in ("upsert", "withdraw"):
        raise HTTPException(status_code=422, detail="operation must be 'upsert' or 'withdraw'")

    expected_keys = _UPSERT_KEYS if operation == "upsert" else _WITHDRAW_KEYS
    actual_keys = frozenset(raw_body.keys())
    unknown = actual_keys - expected_keys
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown or disallowed fields: {sorted(unknown)}")
    missing = expected_keys - actual_keys
    if missing:
        raise HTTPException(status_code=422, detail=f"Missing required fields: {sorted(missing)}")

    event_id = raw_body["event_id"]
    document_id = raw_body["document_id"]
    revision = raw_body["revision"]

    if not _is_nonempty_str(event_id):
        raise HTTPException(status_code=422, detail="event_id must be a non-empty string")
    if not _is_nonempty_str(document_id):
        raise HTTPException(status_code=422, detail="document_id must be a non-empty string")
    if type(revision) is not int or revision < 1:
        raise HTTPException(status_code=422, detail="revision must be a positive integer")

    if operation == "upsert":
        supplier = raw_body["supplier"]
        visibility = raw_body["visibility"]
        excerpt = raw_body["excerpt"]
        if not _is_nonempty_str(supplier):
            raise HTTPException(status_code=422, detail="supplier must be a non-empty string")
        if type(visibility) is not str or visibility not in ("operations", "finance"):
            raise HTTPException(status_code=422, detail="visibility must be 'operations' or 'finance'")
        if type(excerpt) is not str:
            raise HTTPException(status_code=422, detail="excerpt must be a string")
    else:
        supplier = None
        visibility = None
        excerpt = None

    canonical = json.dumps(raw_body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": operation,
        "supplier": supplier,
        "visibility": visibility,
        "excerpt": excerpt,
        "payload_hash": payload_hash,
    }


def _insert_event(cur: psycopg.Cursor[Any], company_id: str, ev: dict[str, Any], status: str) -> None:
    cur.execute(
        """
        INSERT INTO events (
            company_id, event_id, document_id, revision, operation,
            supplier, visibility, excerpt, payload_hash, status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            company_id,
            ev["event_id"],
            ev["document_id"],
            ev["revision"],
            ev["operation"],
            ev["supplier"],
            ev["visibility"],
            ev["excerpt"],
            ev["payload_hash"],
            status,
        ),
    )


@router.post("/events")
async def ingest_event(
    request: Request,
    identity: Identity = Depends(require_feed),
) -> dict[str, str]:
    try:
        raw_body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    ev = _validate_event(raw_body)
    company_id = identity.company_id
    event_id = ev["event_id"]
    document_id = ev["document_id"]
    revision = ev["revision"]

    with psycopg.connect(get_runtime_database_url()) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{company_id}:evt:{event_id}",))
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{company_id}:doc:{document_id}",))

                cur.execute(
                    "SELECT payload_hash FROM events WHERE company_id = %s AND event_id = %s",
                    (company_id, event_id),
                )
                existing_evt = cur.fetchone()
                if existing_evt is not None:
                    if existing_evt[0] == ev["payload_hash"]:
                        return {"status": "retry", "event_id": event_id}
                    raise HTTPException(status_code=409, detail="Conflicting payload for existing event_id")

                cur.execute(
                    """
                    SELECT operation, supplier, visibility, excerpt
                    FROM events
                    WHERE company_id = %s AND document_id = %s AND revision = %s
                      AND status IN ('applied', 'stale')
                    """,
                    (company_id, document_id, revision),
                )
                existing_rev = cur.fetchone()
                if existing_rev is not None:
                    incoming_fields = (ev["operation"], ev["supplier"], ev["visibility"], ev["excerpt"])
                    if existing_rev == incoming_fields:
                        _insert_event(cur, company_id, ev, "duplicate_revision")
                        return {"status": "duplicate_revision", "event_id": event_id}
                    raise HTTPException(status_code=409, detail="Conflicting business fields for existing revision")

                cur.execute(
                    "SELECT latest_revision FROM documents WHERE company_id = %s AND document_id = %s FOR UPDATE",
                    (company_id, document_id),
                )
                doc_row = cur.fetchone()
                if doc_row is not None and revision < doc_row[0]:
                    _insert_event(cur, company_id, ev, "stale")
                    return {"status": "stale", "event_id": event_id}

                _insert_event(cur, company_id, ev, "applied")
                cur.execute(
                    """
                    INSERT INTO documents (
                        company_id, document_id, latest_revision, is_withdrawn,
                        supplier, visibility, excerpt, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, now())
                    ON CONFLICT (company_id, document_id) DO UPDATE SET
                        latest_revision = EXCLUDED.latest_revision,
                        is_withdrawn = EXCLUDED.is_withdrawn,
                        supplier = EXCLUDED.supplier,
                        visibility = EXCLUDED.visibility,
                        excerpt = EXCLUDED.excerpt,
                        updated_at = now()
                    """,
                    (
                        company_id,
                        document_id,
                        revision,
                        ev["operation"] == "withdraw",
                        ev["supplier"],
                        ev["visibility"],
                        ev["excerpt"],
                    ),
                )
                return {"status": "applied", "event_id": event_id}
