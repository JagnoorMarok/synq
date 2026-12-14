import os
import socket
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_concurrent_requests_preserve_order_and_dedup(test_db_url, tokens):
    port = _find_free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        env=os.environ.copy(),
    )

    base_url = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(trust_env=False, timeout=15.0) as http:
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Uvicorn exited early with code {proc.returncode}")
                try:
                    r = http.get(f"{base_url}/healthz", timeout=5.0)
                    if r.status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Live Uvicorn test server failed to start")

            headers = {"Authorization": f"Bearer {tokens['alder_feed']}"}

            # Seed r1 before the concurrent burst so retry and 409 conflict have deterministic targets.
            seed_payload = {
                "event_id": "evt-conc-1",
                "document_id": "conc-doc-01",
                "revision": 1,
                "operation": "upsert",
                "supplier": "Kite Bearings",
                "visibility": "operations",
                "excerpt": "Payment terms: net 15 days.",
            }
            seed_resp = http.post(f"{base_url}/events", headers=headers, json=seed_payload, timeout=10.0)
            assert seed_resp.status_code == 200
            assert seed_resp.json()["status"] == "applied"

        r2_payload = {
            "event_id": "evt-conc-2",
            "document_id": "conc-doc-01",
            "revision": 2,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 20 days.",
        }
        r2_dup_payload = {**r2_payload, "event_id": "evt-conc-2-dup"}
        r3_payload = {
            "event_id": "evt-conc-3",
            "document_id": "conc-doc-01",
            "revision": 3,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 30 days.",
        }
        r4_payload = {
            "event_id": "evt-conc-4",
            "document_id": "conc-doc-01",
            "revision": 4,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 40 days.",
        }
        r5_payload = {
            "event_id": "evt-conc-5",
            "document_id": "conc-doc-01",
            "revision": 5,
            "operation": "upsert",
            "supplier": "Kite Bearings",
            "visibility": "operations",
            "excerpt": "Payment terms: net 45 days.",
        }
        conflict_payload = {
            **seed_payload,
            "excerpt": "Payment terms: net 99 days.",
        }

        burst = [
            r5_payload,
            r2_payload,
            r3_payload,
            r2_dup_payload,
            seed_payload,
            r4_payload,
            seed_payload,
            conflict_payload,
        ]

        def send(payload: dict) -> tuple[int, str]:
            with httpx.Client(trust_env=False, timeout=15.0) as c:
                resp = c.post(f"{base_url}/events", headers=headers, json=payload)
            body = resp.json()
            label = body.get("status", str(resp.status_code)) if resp.status_code == 200 else str(resp.status_code)
            return resp.status_code, label

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(send, burst))

        counts = Counter(label for _, label in results)
        print(f"Concurrency burst status counts: {dict(counts)}")

        assert counts["applied"] + counts["stale"] == 4
        assert counts["duplicate_revision"] == 1
        assert counts["retry"] == 2
        assert counts["409"] == 1

        with psycopg.connect(test_db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT latest_revision, is_withdrawn, supplier, visibility, excerpt
                    FROM documents
                    WHERE company_id = 'alder' AND document_id = 'conc-doc-01'
                    """
                )
                row = cur.fetchone()
                print(f"Final documents row: {row}")
                assert row == (5, False, "Kite Bearings", "operations", "Payment terms: net 45 days.")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
