"""TripMap integration endpoints: mini-program JWT or book-scoped link credential."""

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_creator
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.tripmap import (
    TripMapLinkRequest,
    TripMapLinkResponse,
    TripMapPairCode,
    TripMapStatus,
    TripMapSyncRequest,
    TripMapSyncResponse,
)
from app.services import tripmap_service

router = APIRouter(prefix="/integrations/tripmap")


def _link_token(authorization: str | None = Header(None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少 TripMap 授权")
    return authorization.removeprefix("Bearer ").strip()


@router.get("/books/{book_id}/status", response_model=ApiResponse[TripMapStatus])
async def book_link_status(
    book_id: int,
    response: Response,
    user: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_service.status(db, book_id, user.id))


@router.post("/books/{book_id}/pair-code", response_model=ApiResponse[TripMapPairCode])
@limiter.limit("10/minute")
async def book_pair_code(
    request: Request,
    response: Response,
    book_id: int,
    user: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_service.issue_pair_code(db, book_id, user.id))


@router.delete("/books/{book_id}/link", response_model=ApiResponse[None])
async def revoke_book_link(
    book_id: int,
    user: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    await tripmap_service.revoke_by_creator(db, book_id, user.id)
    return ok(message="已解除关联")


@router.post("/link", response_model=ApiResponse[TripMapLinkResponse])
@limiter.limit("30/minute")
async def link_trip(
    request: Request,
    response: Response,
    body: TripMapLinkRequest,
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_service.redeem_pair_code(db, body))


@router.post("/sync", response_model=ApiResponse[TripMapSyncResponse])
@limiter.limit("60/minute")
async def sync_trip(
    request: Request,
    response: Response,
    body: TripMapSyncRequest,
    token: str = Depends(_link_token),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_service.sync(db, token, body))


@router.delete("/link", response_model=ApiResponse[None])
async def unlink_trip(
    token: str = Depends(_link_token),
    db: AsyncSession = Depends(get_db),
):
    await tripmap_service.revoke_by_token(db, token)
    return ok(message="已解除关联")
