from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import encrypt_secret, generate_session_token, hash_token
from app.models import Organization, OrganizationMembership, User, UserSession
from app.schemas.api import DevLoginRequest, UserOut
from app.services.audit import record_audit
from app.services.domains import slugify_subdomain

router = APIRouter(prefix="/api/auth", tags=["auth"])

_OAUTH_STATES: dict[str, datetime] = {}


def _ensure_personal_org(db: Session, user: User) -> Organization:
    membership = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == user.id)
        .first()
    )
    if membership:
        org = db.query(Organization).filter(Organization.id == membership.organization_id).first()
        if org:
            return org

    base_slug = slugify_subdomain(user.username)
    slug = base_slug
    while db.query(Organization).filter(Organization.slug == slug).first() is not None:
        slug = f"{base_slug}-{secrets.token_hex(2)}"

    org = Organization(name=f"{user.username}'s Workspace", slug=slug, owner_id=user.id)
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=user.id, role="owner"))
    return org


def _issue_session(db: Session, response: Response, user: User) -> str:
    settings = get_settings()
    raw_token = generate_session_token()
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    return raw_token


@router.get("/providers")
def auth_providers():
    settings = get_settings()
    return {
        "github_configured": bool(settings.github_client_id and settings.github_client_secret),
        "dev_login_enabled": settings.environment == "development",
    }


@router.get("/github/login")
def github_login():
    settings = get_settings()
    if not settings.github_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on this server.",
        )
    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = datetime.now(timezone.utc) + timedelta(minutes=10)
    params = urlencode({
        "client_id": settings.github_client_id,
        "redirect_uri": settings.github_redirect_uri,
        "scope": "read:user user:email repo",
        "state": state,
    })
    return RedirectResponse(url=f"https://github.com/login/oauth/authorize?{params}")


@router.get("/github/callback")
async def github_callback(
    code: str,
    state: str,
    request: Request,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    exp = _OAUTH_STATES.pop(state, None)
    if not exp or exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state")

    async with httpx.AsyncClient(timeout=15) as client:
        token_resp = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": settings.github_redirect_uri,
            },
        )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="GitHub OAuth exchange failed")

        user_resp = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
        gh_user = user_resp.json()

        email = gh_user.get("email")
        if not email:
            emails_resp = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
            for item in emails_resp.json():
                if item.get("primary") and item.get("verified"):
                    email = item.get("email")
                    break
        if not email:
            email = f"{gh_user['id']}@users.noreply.github.com"

    gh_id = str(gh_user["id"])
    enc_token, token_nonce = encrypt_secret(access_token)
    user = db.query(User).filter((User.github_id == gh_id) | (User.email == email)).first()
    if not user:
        user = User(
            email=email,
            username=gh_user.get("login", "developer"),
            avatar_url=gh_user.get("avatar_url"),
            github_id=gh_id,
            encrypted_github_token=enc_token,
            github_token_nonce=token_nonce,
        )
        db.add(user)
        db.flush()
    else:
        user.github_id = gh_id
        user.avatar_url = gh_user.get("avatar_url") or user.avatar_url
        user.encrypted_github_token = enc_token
        user.github_token_nonce = token_nonce

    _ensure_personal_org(db, user)
    record_audit(
        db,
        action="auth.github_login",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        ip_address=request.client.host if request.client else None,
    )

    redirect = RedirectResponse(url=f"{settings.frontend_url}/dashboard")
    _issue_session(db, redirect, user)
    return redirect


@router.post("/dev-login", response_model=UserOut)
def dev_login(
    payload: DevLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Development-only sign-in endpoint; disabled in staging and production."""
    settings = get_settings()
    if settings.environment != "development":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    user = db.query(User).filter(User.email == payload.email).first()
    if not user:
        user = User(email=payload.email, username=payload.username)
        db.add(user)
        db.flush()

    _ensure_personal_org(db, user)
    record_audit(
        db,
        action="auth.dev_login",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    _issue_session(db, response, user)
    return user


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/logout")
def logout(
    response: Response,
    db: Session = Depends(get_db),
    opryn_session: str | None = Cookie(default=None),
):
    settings = get_settings()
    if opryn_session:
        session = db.query(UserSession).filter(UserSession.token_hash == hash_token(opryn_session)).first()
        if session and session.revoked_at is None:
            session.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return {"status": "logged_out"}
