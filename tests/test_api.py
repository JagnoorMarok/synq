import json

import psycopg


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_withdrawal_stale_upsert_and_restore(client, tokens):
    # Higher-revision withdrawal (r4)
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={"event_id": "evt-w4", "document_id": "doc-1", "revision": 4, "operation": "withdraw"},
    )
    assert r.status_code == 200
    assert r.json() == {"status": "applied", "event_id": "evt-w4"}

    # Stale upsert (r3) must be recorded as stale and leave doc withdrawn
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-u3",
            "document_id": "doc-1",
            "revision": 3,
            "operation": "upsert",
            "supplier": "Finch Metals",
            "visibility": "operations",
            "excerpt": "Payment terms: net 60 days.",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"status": "stale", "event_id": "evt-u3"}

    ans = client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Finch Metals", "question": "What are the payment terms?"},
    )
    assert ans.status_code == 200
    assert ans.json() == {"status": "insufficient_evidence", "citations": []}

    # Higher upsert (r5) restores the document
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-u5",
            "document_id": "doc-1",
            "revision": 5,
            "operation": "upsert",
            "supplier": "Finch Metals",
            "visibility": "operations",
            "excerpt": "Payment terms: net 30 days.",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"status": "applied", "event_id": "evt-u5"}

    ans = client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Finch Metals", "question": "What are the payment terms?"},
    )
    assert ans.status_code == 200
    assert ans.json() == {
        "status": "answered",
        "net_days": 30,
        "citations": [{"document_id": "doc-1", "revision": 5, "line": "Payment terms: net 30 days."}],
    }


def test_retry_with_reordered_keys_and_conflict(client, tokens):
    payload_a = (
        '{"event_id":"evt-r1","document_id":"doc-r1","revision":1,"operation":"upsert",'
        '"supplier":"Kite Bearings","visibility":"operations","excerpt":"Payment terms: net 30 days."}'
    )
    payload_reordered = (
        '{"excerpt":"Payment terms: net 30 days.","visibility":"operations","supplier":"Kite Bearings",'
        '"operation":"upsert","revision":1,"document_id":"doc-r1","event_id":"evt-r1"}'
    )
    headers = {**_auth(tokens["alder_feed"]), "Content-Type": "application/json"}

    r1 = client.post("/events", headers=headers, content=payload_a)
    assert r1.status_code == 200
    assert r1.json() == {"status": "applied", "event_id": "evt-r1"}

    r2 = client.post("/events", headers=headers, content=payload_reordered)
    assert r2.status_code == 200
    assert r2.json() == {"status": "retry", "event_id": "evt-r1"}

    # Modified payload on same event_id -> 409
    r3 = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-r1",
            "document_id": "doc-r1",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 45 days.",
        },
    )
    assert r3.status_code == 409


def test_duplicate_revision_and_stale_revision_conflict(client, tokens):
    # Apply r3 first
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-d3",
            "document_id": "doc-d",
            "revision": 3,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "finance",
            "excerpt": "Payment terms: net 45 days.",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "applied"

    # Older r2 arrives -> stale
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-d2",
            "document_id": "doc-d",
            "revision": 2,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 60 days.",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "stale"

    # New event_id with identical (doc-d, r2) business fields -> duplicate_revision
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-d2-dup",
            "document_id": "doc-d",
            "revision": 2,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 60 days.",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"status": "duplicate_revision", "event_id": "evt-d2-dup"}

    # New event_id with same (doc-d, r2) but changed business field -> 409 even though r2 is stale
    r = client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "evt-d2-bad",
            "document_id": "doc-d",
            "revision": 2,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 61 days.",
        },
    )
    assert r.status_code == 409


def test_company_and_role_isolation(client, tokens):
    # Auth failures (401)
    assert client.post("/events", json={"operation": "withdraw"}).status_code == 401
    assert client.post("/events", headers=_auth("wrong-token"), json={}).status_code == 401
    assert client.post("/answers", json={"supplier": "Kite Bearings", "question": "What are the payment terms?"}).status_code == 401

    # Role failures (403)
    assert client.post("/events", headers=_auth(tokens["alder_ops"]), json={}).status_code == 403
    assert client.post(
        "/answers",
        headers=_auth(tokens["alder_feed"]),
        json={"supplier": "Kite Bearings", "question": "What are the payment terms?"},
    ).status_code == 403

    # Alder r1 operations, then Alder r2 finance (same doc terms-01)
    client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "a-1",
            "document_id": "terms-01",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 30 days.",
        },
    )
    client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "a-2",
            "document_id": "terms-01",
            "revision": 2,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "finance",
            "excerpt": "Payment terms: net 45 days.",
        },
    )

    # Birch r1 operations with same supplier and document_id
    client.post(
        "/events",
        headers=_auth(tokens["birch_feed"]),
        json={
            "event_id": "a-1",
            "document_id": "terms-01",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 90 days.",
        },
    )

    # Alder ops must NOT see finance r2 and must NOT fall back to r1
    r_alder_ops = client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "  kite bearings ", "question": "  what are the payment terms?  "},
    )
    assert r_alder_ops.status_code == 200
    assert r_alder_ops.json() == {"status": "insufficient_evidence", "citations": []}

    # Alder finance sees r2 (45 days)
    r_alder_fin = client.post(
        "/answers",
        headers=_auth(tokens["alder_finance"]),
        json={"supplier": "Kite Bearings", "question": "What are the payment terms?"},
    )
    assert r_alder_fin.status_code == 200
    assert r_alder_fin.json() == {
        "status": "answered",
        "net_days": 45,
        "citations": [{"document_id": "terms-01", "revision": 2, "line": "Payment terms: net 45 days."}],
    }

    # Birch ops sees Birch's r1 (90 days), isolated from Alder
    r_birch_ops = client.post(
        "/answers",
        headers=_auth(tokens["birch_ops"]),
        json={"supplier": "Kite Bearings", "question": "What are the payment terms?"},
    )
    assert r_birch_ops.status_code == 200
    assert r_birch_ops.json() == {
        "status": "answered",
        "net_days": 90,
        "citations": [{"document_id": "terms-01", "revision": 1, "line": "Payment terms: net 90 days."}],
    }


def test_payment_terms_matching_conflicts_and_validation(client, tokens, test_db_url):
    # Cedar Components with prose mentioning days but not matching exact line -> insufficient_evidence
    client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "c-1",
            "document_id": "terms-04",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Cedar Components",
            "visibility": "operations",
            "excerpt": "A review was requested 10 days ago. Payment terms will be confirmed later.",
        },
    )
    ans = client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Cedar Components", "question": "What are the payment terms?"},
    )
    assert ans.status_code == 200
    assert ans.json() == {"status": "insufficient_evidence", "citations": []}

    # Two active docs for Kite Bearings with conflicting terms -> conflicting_evidence
    client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "k-1",
            "document_id": "terms-01",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 30 days.",
        },
    )
    client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "k-2",
            "document_id": "terms-02",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 45 days.",
        },
    )
    ans = client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Kite Bearings", "question": "What are the payment terms?"},
    )
    assert ans.status_code == 200
    assert ans.json() == {
        "status": "conflicting_evidence",
        "citations": [
            {"document_id": "terms-01", "revision": 1, "line": "Payment terms: net 30 days."},
            {"document_id": "terms-02", "revision": 1, "line": "Payment terms: net 45 days."},
        ],
    }

    # Malformed payloads -> 400/422 without changing DB state
    assert client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "bad-bool",
            "document_id": "terms-01",
            "revision": True,
            "operation": "withdraw",
        },
    ).status_code in (400, 422)

    assert client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "bad-null",
            "document_id": "terms-01",
            "revision": 9,
            "operation": "withdraw",
            "supplier": None,
        },
    ).status_code in (400, 422)

    assert client.post(
        "/events",
        headers=_auth(tokens["alder_feed"]),
        json={
            "event_id": "bad-extra",
            "document_id": "terms-01",
            "revision": 9,
            "operation": "withdraw",
            "extra": "nope",
        },
    ).status_code in (400, 422)

    assert client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Kite Bearings", "question": "Who is the CEO?"},
    ).status_code == 400

    assert client.post(
        "/answers",
        headers=_auth(tokens["alder_ops"]),
        json={"supplier": "Kite Bearings", "question": "What are the payment terms?", "extra": 1},
    ).status_code in (400, 422)

    with psycopg.connect(test_db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM events WHERE event_id LIKE 'bad-%'")
            assert cur.fetchone()[0] == 0
