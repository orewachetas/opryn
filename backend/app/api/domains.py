from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models import Domain, User
from app.schemas.api import DomainCheckOut
from app.services.domains import build_hostname, slugify_subdomain, validate_subdomain

router = APIRouter(prefix="/api/domains", tags=["domains"])


@router.get("/check", response_model=DomainCheckOut)
def check_domain(
    subdomain: str = Query(..., min_length=1, max_length=63),
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    cleaned = slugify_subdomain(subdomain)
    valid, reason = validate_subdomain(cleaned)
    hostname = build_hostname(cleaned)
    if not valid:
        return DomainCheckOut(subdomain=cleaned, hostname=hostname, available=False, reason=reason)

    existing = db.query(Domain).filter(Domain.subdomain == cleaned).first()
    if existing:
        return DomainCheckOut(
            subdomain=cleaned,
            hostname=hostname,
            available=False,
            reason="Subdomain is already taken.",
        )

    return DomainCheckOut(subdomain=cleaned, hostname=hostname, available=True)
