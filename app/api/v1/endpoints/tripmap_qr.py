"""TripMap's optional QR pairing flow."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.tripmap import (
    TripMapQrApprovalRequest,
    TripMapQrApprovalResponse,
    TripMapQrCancelResponse,
    TripMapQrPollRequest,
    TripMapQrPreviewResponse,
    TripMapQrStartRequest,
    TripMapQrStartResponse,
    TripMapQrStatusResponse,
)
from app.services import tripmap_qr_service

router = APIRouter(prefix="/integrations/tripmap/qr")


@router.post("/start", response_model=ApiResponse[TripMapQrStartResponse])
@limiter.limit("30/minute")
async def start(request: Request, response: Response, body: TripMapQrStartRequest,
                db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_qr_service.start(db, body))


@router.post("/preview", response_model=ApiResponse[TripMapQrPreviewResponse])
@limiter.limit("30/minute")
async def preview(request: Request, response: Response, body: TripMapQrApprovalRequest,
                  user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_qr_service.preview(db, body, user.id))


@router.post("/approve", response_model=ApiResponse[TripMapQrApprovalResponse])
@limiter.limit("30/minute")
async def approve(request: Request, response: Response, body: TripMapQrApprovalRequest,
                  user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_qr_service.approve(db, body, user.id))


@router.post("/status", response_model=ApiResponse[TripMapQrStatusResponse])
@limiter.limit("180/minute")
async def status(request: Request, response: Response, body: TripMapQrPollRequest,
                 db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_qr_service.status(db, body.poll_token.get_secret_value()))


@router.post("/cancel", response_model=ApiResponse[TripMapQrCancelResponse])
@limiter.limit("30/minute")
async def cancel(request: Request, response: Response, body: TripMapQrPollRequest,
                 db: AsyncSession = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return ok(await tripmap_qr_service.cancel(db, body.poll_token.get_secret_value()))
