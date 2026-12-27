from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.core.security import decrypt_secret
from app.models import User

router = APIRouter(prefix="/api/github", tags=["github"])


class GitHubRepoOut(BaseModel):
    id: int
    name: str
    full_name: str
    private: bool
    default_branch: str
    language: str | None = None
    updated_at: str | None = None
    html_url: str


@router.get("/repos", response_model=list[GitHubRepoOut])
async def list_user_github_repos(current_user: User = Depends(get_current_user)):
    if not current_user.encrypted_github_token or not current_user.github_token_nonce:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No GitHub OAuth token linked to this account. Sign in with GitHub first.",
        )

    token = decrypt_secret(current_user.encrypted_github_token, current_user.github_token_nonce)
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            "https://api.github.com/user/repos",
            params={"sort": "updated", "per_page": 100, "affiliation": "owner,collaborator,organization_member"},
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
        )
    if resp.status_code == 401:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="GitHub token expired; please sign in again.")
    if resp.status_code != 200:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to fetch repositories from GitHub.")

    repos = resp.json()
    return [
        GitHubRepoOut(
            id=r["id"],
            name=r["name"],
            full_name=r["full_name"],
            private=bool(r.get("private", False)),
            default_branch=r.get("default_branch", "main"),
            language=r.get("language"),
            updated_at=r.get("updated_at"),
            html_url=r["html_url"],
        )
        for r in repos
    ]
