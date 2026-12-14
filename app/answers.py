import re
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import Identity, require_reader
from app.config import get_runtime_database_url

router = APIRouter()

_ALLOWED_KEYS = frozenset({"supplier", "question"})
_SUPPORTED_QUESTION = "what are the payment terms?"
_TERMS_RE = re.compile(r"^Payment terms: net ([1-9]\d*) days\.$")


def _validate_query(raw_body: Any) -> tuple[str, str]:
    if type(raw_body) is not dict:
        raise HTTPException(status_code=422, detail="Request body must be a JSON object")

    actual_keys = frozenset(raw_body.keys())
    unknown = actual_keys - _ALLOWED_KEYS
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown fields: {sorted(unknown)}")
    missing = _ALLOWED_KEYS - actual_keys
    if missing:
        raise HTTPException(status_code=422, detail=f"Missing required fields: {sorted(missing)}")

    supplier = raw_body["supplier"]
    question = raw_body["question"]
    if type(supplier) is not str or len(supplier.strip()) == 0:
        raise HTTPException(status_code=422, detail="supplier must be a non-empty string")
    if type(question) is not str:
        raise HTTPException(status_code=422, detail="question must be a string")

    if question.strip().lower() != _SUPPORTED_QUESTION:
        raise HTTPException(status_code=400, detail="Unsupported question")

    return supplier, question


@router.post("/answers")
async def answer_question(
    request: Request,
    identity: Identity = Depends(require_reader),
) -> dict[str, Any]:
    try:
        raw_body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    supplier, _ = _validate_query(raw_body)
    allowed_visibilities = ["operations"] if identity.role == "operations" else ["operations", "finance"]

    with psycopg.connect(get_runtime_database_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT document_id, latest_revision, excerpt
                FROM documents
                WHERE company_id = %s
                  AND LOWER(TRIM(supplier)) = LOWER(TRIM(%s))
                  AND is_withdrawn = FALSE
                  AND visibility = ANY(%s)
                ORDER BY document_id ASC
                """,
                (identity.company_id, supplier, allowed_visibilities),
            )
            rows = cur.fetchall()

    citations: list[dict[str, Any]] = []
    distinct_days: set[int] = set()

    for document_id, revision, excerpt in rows:
        if not excerpt:
            continue
        for line in excerpt.splitlines():
            match = _TERMS_RE.match(line)
            if match:
                distinct_days.add(int(match.group(1)))
                citations.append({
                    "document_id": document_id,
                    "revision": revision,
                    "line": line,
                })

    if not citations:
        return {"status": "insufficient_evidence", "citations": []}
    if len(distinct_days) == 1:
        return {
            "status": "answered",
            "net_days": next(iter(distinct_days)),
            "citations": citations,
        }
    return {"status": "conflicting_evidence", "citations": citations}
