"""Long-lived API token issuance and lookup.

Tokens look like `pgrph_<43 base64url chars>`. Only their SHA-256 hash is
stored; the plaintext is shown to the user once at creation and never
retrievable again. Tokens carry no expiry — revocation is the only way
to invalidate them.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models import ApiToken, User

TOKEN_PREFIX = "pgrph_"
_PREFIX_DISPLAY_LEN = 8  # how many chars after the prefix to remember for the UI


def generate_token() -> tuple[str, str, str]:
    """Returns (plaintext, sha256_hex, prefix_display)."""
    secret = secrets.token_urlsafe(32)
    plaintext = f"{TOKEN_PREFIX}{secret}"
    return plaintext, hash_token(plaintext), secret[:_PREFIX_DISPLAY_LEN]


def hash_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def is_api_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


def resolve_api_token(token: str, db: Session) -> User | None:
    """Look up an active token, bump its last_used_at, return its owner."""
    token_hash = hash_token(token)
    api_token = (
        db.query(ApiToken)
        .filter(ApiToken.token_hash == token_hash, ApiToken.revoked_at.is_(None))
        .first()
    )
    if api_token is None:
        return None
    api_token.last_used_at = datetime.now(timezone.utc)
    db.commit()
    return api_token.user
