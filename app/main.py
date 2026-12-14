import psycopg
from fastapi import FastAPI, HTTPException

from app.answers import router as answers_router
from app.config import get_runtime_database_url
from app.events import router as events_router

app = FastAPI(title="Synq Procurement Terms API")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    try:
        with psycopg.connect(get_runtime_database_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
    except Exception:
        raise HTTPException(status_code=503, detail="Database health check failed")
    return {"status": "ok"}


app.include_router(events_router)
app.include_router(answers_router)
