from __future__ import annotations

import re
import secrets

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Domain

RESERVED_SUBDOMAINS = frozenset({
    "www",
    "api",
    "app",
    "admin",
    "auth",
    "login",
    "signup",
    "dashboard",
    "console",
    "mail",
    "smtp",
    "imap",
    "status",
    "docs",
    "cdn",
    "static",
    "assets",
    "billing",
    "support",
    "internal",
    "opryn",
    "root",
    "localhost",
    "ns1",
    "ns2",
    "ws",
    "wss",
})


def slugify_subdomain(raw: str) -> str:
    """Convert an arbitrary project name into a DNS-safe RFC 1123 subdomain label."""
    slug = raw.strip().lower()
    slug = re.sub(r"[^a-z0-9-]+", "-", slug)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    if len(slug) < 3:
        slug = f"app-{slug}" if slug else f"app-{secrets.token_hex(2)}"
    return slug[:48].rstrip("-")


def validate_subdomain(subdomain: str) -> tuple[bool, str | None]:
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{1,61}[a-z0-9])?", subdomain):
        return False, "Subdomain must be 3-63 lowercase alphanumeric characters or hyphens."
    if subdomain in RESERVED_SUBDOMAINS:
        return False, f"'{subdomain}' is a reserved platform subdomain."
    return True, None


def allocate_unique_subdomain(db: Session, requested: str) -> str:
    """Return a unique, non-reserved subdomain, appending a short suffix on collision."""
    base = slugify_subdomain(requested)
    if base in RESERVED_SUBDOMAINS:
        base = f"{base}-app"

    candidate = base
    while db.query(Domain).filter(Domain.subdomain == candidate).first() is not None:
        candidate = f"{base[:40]}-{secrets.token_hex(2)}"
    return candidate


def build_hostname(subdomain: str) -> str:
    return f"{subdomain}.{get_settings().opryn_base_domain}"
