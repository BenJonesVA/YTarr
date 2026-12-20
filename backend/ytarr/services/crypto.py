"""Encryption at rest for per-user secrets (YouTube cookies), keyed from the app's secret key."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from ytarr.config import get_env


def _fernet() -> Fernet:
    digest = hashlib.sha256(b"ytarr-user-secrets:" + get_env().secret_key().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str | None:
    """None when the key changed (secret.key replaced) or the data is damaged."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None
