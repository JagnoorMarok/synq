import hmac
import os
from dataclasses import dataclass
from fastapi import Depends, Header, HTTPException

from app.config import load_env


@dataclass(frozen=True)
class Identity:
    name: str
    company_id: str
    role: str


_TOKEN_SPECS = (
    ("ALDER_FEED_TOKEN", Identity(name="alder_feed", company_id="alder", role="feed")),
    ("BIRCH_FEED_TOKEN", Identity(name="birch_feed", company_id="birch", role="feed")),
    ("ALDER_OPS_TOKEN", Identity(name="alder_ops", company_id="alder", role="operations")),
    ("ALDER_FINANCE_TOKEN", Identity(name="alder_finance", company_id="alder", role="finance")),
    ("BIRCH_OPS_TOKEN", Identity(name="birch_ops", company_id="birch", role="operations")),
    ("BIRCH_FINANCE_TOKEN", Identity(name="birch_finance", company_id="birch", role="finance")),
)


def _lookup_identity(token: str) -> Identity | None:
    load_env()
    for env_var, identity in _TOKEN_SPECS:
        expected = os.getenv(env_var)
        if expected and hmac.compare_digest(token, expected):
            return identity
    return None


def get_current_identity(authorization: str | None = Header(default=None)) -> Identity:
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise HTTPException(status_code=401, detail="Invalid Authorization header")
    identity = _lookup_identity(parts[1])
    if identity is None:
        raise HTTPException(status_code=401, detail="Invalid bearer token")
    return identity


def require_feed(identity: Identity = Depends(get_current_identity)) -> Identity:
    if identity.role != "feed":
        raise HTTPException(status_code=403, detail="Feed role required")
    return identity


def require_reader(identity: Identity = Depends(get_current_identity)) -> Identity:
    if identity.role not in ("operations", "finance"):
        raise HTTPException(status_code=403, detail="Reader role required")
    return identity
