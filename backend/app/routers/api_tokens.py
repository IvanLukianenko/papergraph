from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import ApiToken, User
from ..schemas import ApiTokenCreate, ApiTokenOut, ApiTokenWithSecret
from ..services.tokens import generate_token

router = APIRouter(prefix="/api/auth/api-tokens", tags=["api-tokens"])


@router.get("", response_model=list[ApiTokenOut])
def list_tokens(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> list[ApiTokenOut]:
    rows = (
        db.query(ApiToken)
        .filter(ApiToken.user_id == current.id)
        .order_by(ApiToken.created_at.desc())
        .all()
    )
    return [ApiTokenOut.model_validate(t) for t in rows]


@router.post("", response_model=ApiTokenWithSecret, status_code=status.HTTP_201_CREATED)
def create_token(
    payload: ApiTokenCreate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> ApiTokenWithSecret:
    plaintext, hashed, prefix = generate_token()
    token = ApiToken(
        user_id=current.id,
        name=payload.name.strip(),
        token_hash=hashed,
        token_prefix=prefix,
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    return ApiTokenWithSecret(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        revoked_at=token.revoked_at,
        token=plaintext,
    )


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(
    token_id: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    token = db.get(ApiToken, token_id)
    if token is None or token.user_id != current.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Token not found")
    if token.revoked_at is None:
        token.revoked_at = datetime.now(timezone.utc)
        db.commit()
