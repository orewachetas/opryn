from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
from pathlib import Path
from typing import Iterable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_COMMON_SECRET_PATTERNS = [
    re.compile(r"(gh[pousr]_[A-Za-z0-9_]{12,})"),
    re.compile(r"(sk-[A-Za-z0-9_-]{16,})"),
    re.compile(r"(AKIA[0-9A-Z]{16})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9._\-]{16,})", re.IGNORECASE),
]


def _derive_key(master_key: str) -> bytes:
    """Derive a 256-bit AES key from the configured master key."""
    return hashlib.sha256(master_key.encode("utf-8")).digest()


def encrypt_secret(plaintext: str) -> tuple[str, str]:
    """Encrypt a secret with AES-256-GCM. Returns (ciphertext_b64, nonce_b64)."""
    key = _derive_key(get_settings().opryn_master_key)
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(ct).decode("ascii"), base64.b64encode(nonce).decode("ascii")


def decrypt_secret(ciphertext_b64: str, nonce_b64: str) -> str:
    """Decrypt an AES-256-GCM encrypted secret."""
    key = _derive_key(get_settings().opryn_master_key)
    aesgcm = AESGCM(key)
    ct = base64.b64decode(ciphertext_b64)
    nonce = base64.b64decode(nonce_b64)
    return aesgcm.decrypt(nonce, ct, None).decode("utf-8")


def mask_secret(value: str) -> str:
    """Return a safe masked preview without exposing the secret."""
    if len(value) <= 4:
        return "••••"
    return f"{'•' * 8}{value[-4:]}"


def redact_secrets(text: str, secret_values: Iterable[str] = ()) -> str:
    """Scrub known secret values and common token patterns from logs/prompts."""
    redacted = text
    for secret in secret_values:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, "[REDACTED]")
    for pattern in _COMMON_SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    secret = get_settings().opryn_master_key.encode("utf-8")
    return hmac.new(secret, token.encode("utf-8"), hashlib.sha256).hexdigest()


def is_safe_relative_path(base_dir: Path, rel_path: str) -> Path | None:
    """Ensure a relative path resolves strictly inside base_dir (blocks path traversal)."""
    if not rel_path or rel_path.startswith("/") or "\x00" in rel_path:
        return None
    candidate = (base_dir / rel_path).resolve()
    base_resolved = base_dir.resolve()
    if candidate == base_resolved or str(candidate).startswith(str(base_resolved) + os.sep):
        return candidate
    return None


def validate_outbound_host(host: str) -> tuple[bool, str | None]:
    """Block SSRF targets: loopback, private RFC1918 CIDRs, link-local, and cloud metadata."""
    cleaned = host.strip().lower()
    if cleaned in {"localhost", "metadata.google.internal"}:
        return False, f"Outbound access to '{cleaned}' is blocked."
    try:
        ip = ipaddress.ip_address(cleaned)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            return False, f"Outbound access to non-public IP '{cleaned}' is blocked."
    except ValueError:
        pass
    return True, None
