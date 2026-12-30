"""QR pairing: public scan preview + creator approval + private polling claim."""

import base64
import hashlib
import re
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tripmap_link import TripMapLink
from app.models.tripmap_qr_session import TripMapQrSession
from app.schemas.tripmap import TripMapQrApprovalRequest, TripMapQrStartRequest
from app.services import tripmap_qr_store
from app.services.tripmap_service import (
    _as_utc,
    _check_range,
    _check_writable,
    _creator_book,
    _digest,
    _invalid_credential,
    _locked_book,
    _locked_link,
    _utcnow,
)

_CLEANUP_LIMIT = 50


async def start(db: AsyncSession, body: TripMapQrStartRequest) -> dict:
    now = _utcnow()
    # Bound the maintenance cost per start. Do not lock an in-use session;
    # an expired session can no longer be approved or claimed.
    expired_ids = (
        await db.execute(
            select(TripMapQrSession.id)
            .where(TripMapQrSession.expires_at <= now)
            .order_by(TripMapQrSession.expires_at, TripMapQrSession.id)
            .limit(_CLEANUP_LIMIT)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    if expired_ids:
        await db.execute(
            delete(TripMapQrSession).where(TripMapQrSession.id.in_(expired_ids))
            .execution_options(synchronize_session=False)
        )

    code = secrets.token_urlsafe(16)
    poll_token = secrets.token_urlsafe(32)
    session = TripMapQrSession(
        code_digest=_digest(code),
        poll_digest=_digest(poll_token),
        trip_id=body.trip_id,
        trip_name=body.trip_name,
        start_date=body.start_date,
        end_date=body.end_date,
        expires_at=now + timedelta(minutes=5),
    )
    db.add(session)
    await db.flush()
    return {
        "code": code,
        "poll_token": poll_token,
        "expires_at": _as_utc(session.expires_at),
    }


async def _locked_session(db: AsyncSession, session_id: int) -> TripMapQrSession | None:
    return (
        await db.execute(
            select(TripMapQrSession)
            .where(TripMapQrSession.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _locked_scanned_session(db: AsyncSession, code: str) -> TripMapQrSession:
    if not re.fullmatch(r"[A-Za-z0-9_-]{22}", code):
        raise HTTPException(status_code=410, detail="二维码无效或已过期")
    digest = _digest(code)
    session = (
        await db.execute(
            select(TripMapQrSession)
            .where(TripMapQrSession.code_digest == digest)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if not session or session.expires_at <= _utcnow() or session.cancelled_at is not None:
        raise HTTPException(status_code=410, detail="二维码无效或已过期")
    return session


async def _validate_approval(
    db: AsyncSession, body: TripMapQrApprovalRequest, creator_id: int
):
    # All paths touching multiple resources lock Book first, then QR session,
    # and finally the manual/active grant (TripMapLink). Cancellation touches
    # only the QR row; it can never remove a claimed link.
    book = await _creator_book(db, body.book_id, creator_id)
    _check_writable(book)
    _check_range(book)
    session = await _locked_scanned_session(db, body.code.get_secret_value())
    if session.claimed_at is not None:
        raise HTTPException(status_code=409, detail="该扫码关联已完成")
    if (session.start_date, session.end_date) != (book.start_date, book.end_date):
        raise HTTPException(status_code=409, detail="TripMap 行程与账本的旅行日期不一致")
    if session.approved_creator_id is not None and (
        session.approved_book_id != book.id or session.approved_creator_id != creator_id
    ):
        raise HTTPException(status_code=409, detail="该二维码已被其他账本确认")
    link = await _locked_link(db, book.id)
    if link and link.token_digest and link.creator_id == creator_id:
        raise HTTPException(status_code=409, detail="账本已关联 TripMap，请先解除关联")
    await tripmap_qr_store.ensure_no_reservation(
        db, book.id, creator_id, _utcnow(), except_session_id=session.id
    )
    return book, session


async def preview(db: AsyncSession, body: TripMapQrApprovalRequest, creator_id: int) -> dict:
    _, session = await _validate_approval(db, body, creator_id)
    return {
        "trip_name": session.trip_name,
        "start_date": session.start_date,
        "end_date": session.end_date,
        "expires_at": _as_utc(session.expires_at),
    }


async def approve(db: AsyncSession, body: TripMapQrApprovalRequest, creator_id: int) -> dict:
    book, session = await _validate_approval(db, body, creator_id)
    # Repeating approval with the same book/creator is harmless until claimed.
    session.approved_book_id = book.id
    session.approved_creator_id = creator_id
    await db.flush()
    return {"approved": True}


def _scoped_token(poll_token: str) -> str:
    # Domain-separated derivation lets the same polling credential replay the
    # exact link token after a lost HTTP response, without storing any raw token.
    digest = hashlib.sha256(b"tripmap-link:v1:qr-claim\x00" + poll_token.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def _lookup_poll(db: AsyncSession, poll_token: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", poll_token):
        raise _invalid_credential()
    return (
        await db.execute(
            select(TripMapQrSession.id, TripMapQrSession.approved_book_id)
            .where(TripMapQrSession.poll_digest == _digest(poll_token))
        )
    ).one_or_none()


def _status(value: str, link: dict | None = None) -> dict:
    return {"status": value, "link": link}


def _response_for_link(book, token: str) -> dict:
    return _status("linked", {
        "token": token, "book_id": book.id, "book_title": book.title,
        "start_date": book.start_date, "end_date": book.end_date,
    })


async def status(db: AsyncSession, poll_token: str) -> dict:
    found = await _lookup_poll(db, poll_token)
    if found is None:
        # Unknown/purged tokens do not distinguish between expired records.
        return _status("expired")

    # First lookup was only a locator. If approval lands between that lookup
    # and the locking read, report pending once rather than reverse lock order;
    # the next poll will acquire Book first and finish the claim.
    book = await _locked_book(db, found.approved_book_id) if found.approved_book_id is not None else None
    session = await _locked_session(db, found.id)
    now = _utcnow()
    if session is None or session.expires_at <= now:
        return _status("expired")
    if session.cancelled_at is not None:
        return _status("cancelled")
    if session.approved_creator_id is None:
        return _status("pending")
    if found.approved_book_id is None and session.approved_book_id is not None:
        return _status("pending")
    if (
        book is None or book.id != session.approved_book_id
        or book.creator_id != session.approved_creator_id
    ):
        session.cancelled_at = now
        await db.flush()
        return _status("cancelled")

    token = _scoped_token(poll_token)
    digest = _digest(token)
    link = await _locked_link(db, book.id)
    if session.claimed_at is not None:
        # Revocation or replacement can never revive the old deterministic token.
        if (
            not link or not link.token_digest
            or not secrets.compare_digest(link.token_digest, digest)
            or link.creator_id != book.creator_id or link.trip_id != session.trip_id
        ):
            session.cancelled_at = now
            await db.flush()
            return _status("cancelled")
        return _response_for_link(book, token)

    # Approval is a short-lived reservation, not an actual link. Recheck every
    # condition before minting it, because the book may have changed since approval.
    if (
        book.is_locked
        or (book.start_date, book.end_date) != (session.start_date, session.end_date)
        or (link and link.token_digest and link.creator_id == book.creator_id)
    ):
        session.cancelled_at = now
        await db.flush()
        return _status("cancelled")
    if link is None:
        link = TripMapLink(book_id=book.id, creator_id=book.creator_id)
        db.add(link)
    link.creator_id = book.creator_id
    link.pair_digest = None
    link.pair_expires_at = None
    link.token_digest = digest
    link.trip_id = session.trip_id
    link.trip_name = session.trip_name
    link.last_synced_at = None
    session.claimed_at = now
    await db.flush()
    return _response_for_link(book, token)


async def cancel(db: AsyncSession, poll_token: str) -> dict:
    found = await _lookup_poll(db, poll_token)
    if found is None:
        return {"cancelled": False}
    # No book or link mutation here. In particular, a cancellation arriving
    # just after claim cannot silently unlink an already-active book.
    session = await _locked_session(db, found.id)
    now = _utcnow()
    if session is None or session.expires_at <= now or session.claimed_at is not None:
        return {"cancelled": False}
    if session.cancelled_at is None:
        session.cancelled_at = now
        await db.flush()
    return {"cancelled": True}
