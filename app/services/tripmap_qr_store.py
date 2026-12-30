"""Reservation checks shared by manual pairing and QR claim.

Call only after locking the book row. Book -> QR row is the consistent lock order.
"""

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tripmap_qr_session import TripMapQrSession


async def ensure_no_reservation(
    db: AsyncSession, book_id: int, creator_id: int, now: datetime, *,
    except_session_id: int | None = None,
) -> None:
    query = select(TripMapQrSession.id).where(
        TripMapQrSession.approved_book_id == book_id,
        TripMapQrSession.approved_creator_id == creator_id,
        TripMapQrSession.expires_at > now,
        TripMapQrSession.claimed_at.is_(None),
        TripMapQrSession.cancelled_at.is_(None),
    )
    if except_session_id is not None:
        query = query.where(TripMapQrSession.id != except_session_id)
    if (await db.execute(query.limit(1).with_for_update())).first():
        raise HTTPException(status_code=409, detail="账本有待完成的 TripMap 扫码关联，请先解除或等待过期")


async def invalidate_book_sessions(db: AsyncSession, book_id: int, now: datetime) -> None:
    # A creator may revoke an approval before a TripMap link exists. This also
    # disables replay of any already-claimed session for that book.
    await db.execute(
        update(TripMapQrSession)
        .where(
            TripMapQrSession.approved_book_id == book_id,
            TripMapQrSession.expires_at > now,
            TripMapQrSession.cancelled_at.is_(None),
        )
        .values(cancelled_at=now)
        .execution_options(synchronize_session="fetch")
    )
