from fastapi import APIRouter, Depends, HTTPException, status

from ..auth import get_current_user
from ..models import User
from ..schemas import FetchRequest, FetchResult
from ..services.fetch import fetch_metadata

router = APIRouter(prefix="/api/fetch", tags=["fetch"])


@router.post("", response_model=FetchResult)
async def fetch_paper(
    payload: FetchRequest,
    _: User = Depends(get_current_user),
) -> FetchResult:
    result = await fetch_metadata(payload.query)
    if not result:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Could not resolve paper from that query")
    return result
