"""TripMap integration: scoped and revocable credentials, non-destructive sync."""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.book import Book
from app.models.schedule import Schedule
from app.models.tripmap_link import TripMapLink
from app.schemas.tripmap import TripMapLinkRequest, TripMapStop, TripMapSyncRequest
from app.utils.constants import get_day_of_week
from app.services import tripmap_qr_store


def _utcnow() -> datetime:
    # 与项目其他 MySQL DateTime 字段一致，以 UTC 无时区存储。
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None else None


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _invalid_credential() -> HTTPException:
    return HTTPException(status_code=401, detail="TripMap 授权无效、已过期或已撤销")


@dataclass(frozen=True)
class _BookScope:
    id: int
    creator_id: int
    is_locked: bool
    start_date: str | None
    end_date: str | None
    title: str


async def _locked_book(db: AsyncSession, book_id: int) -> _BookScope | None:
    # 每个写操作统一先锁账本行，再锁绑定行；即使尚无绑定记录也能串行化。
    row = (
        await db.execute(
            select(Book.id, Book.creator_id, Book.is_locked,
                   Book.start_date, Book.end_date, Book.title)
            .where(Book.id == book_id)
            .with_for_update()
        )
    ).mappings().one_or_none()
    return _BookScope(**row) if row else None

async def _creator_book(db: AsyncSession, book_id: int, creator_id: int) -> _BookScope:
    book = await _locked_book(db, book_id)
    if book is None:
        raise NotFoundError("账本不存在")
    if book.creator_id != creator_id:
        raise ForbiddenError("仅账本创建者可执行此操作")
    return book


async def _locked_link(db: AsyncSession, book_id: int) -> TripMapLink | None:
    return (
        await db.execute(
            select(TripMapLink)
            .where(TripMapLink.book_id == book_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _check_writable(book: _BookScope) -> None:
    if book.is_locked:
        raise ForbiddenError("账本已结账锁定，请先由创建者解锁后再操作")


def _check_range(book: _BookScope) -> None:
    if not book.start_date or not book.end_date:
        raise BadRequestError("请先设置账本旅行范围")


async def status(db: AsyncSession, book_id: int, creator_id: int) -> dict:
    book = await _creator_book(db, book_id, creator_id)
    link = await _locked_link(db, book.id)
    linked = bool(link and link.token_digest and link.creator_id == book.creator_id)
    return {
        "linked": linked,
        "trip_name": link.trip_name if linked else None,
        "last_synced_at": _as_utc(link.last_synced_at) if linked else None,
    }


async def issue_pair_code(db: AsyncSession, book_id: int, creator_id: int) -> dict:
    book = await _creator_book(db, book_id, creator_id)
    _check_writable(book)
    _check_range(book)
    await tripmap_qr_store.ensure_no_reservation(db, book.id, creator_id, _utcnow())
    link = await _locked_link(db, book.id)
    if link and link.creator_id == creator_id and link.token_digest:
        raise HTTPException(status_code=409, detail="账本已关联 TripMap，请先解除关联")
    if link is None:
        link = TripMapLink(book_id=book.id, creator_id=creator_id)
        db.add(link)
    else:
        link.creator_id = creator_id
        link.token_digest = None
        link.trip_id = None
        link.trip_name = None
        link.last_synced_at = None
    code = secrets.token_urlsafe(16)
    link.pair_digest = _digest(code)
    link.pair_expires_at = _utcnow() + timedelta(minutes=10)
    await db.flush()
    return {"code": code, "expires_at": _as_utc(link.pair_expires_at)}


async def _resolve_locked(
    db: AsyncSession, value: str, *, is_pair_code: bool
) -> tuple[_BookScope, TripMapLink]:
    pattern = r"[A-Za-z0-9_-]{22}" if is_pair_code else r"[A-Za-z0-9_-]{43}"
    if not re.fullmatch(pattern, value):
        raise _invalid_credential()
    digest = _digest(value)
    column = TripMapLink.pair_digest if is_pair_code else TripMapLink.token_digest
    book_id = (
        await db.execute(select(TripMapLink.book_id).where(column == digest))
    ).scalar_one_or_none()
    if book_id is None:
        raise _invalid_credential()
    book = await _locked_book(db, book_id)
    if book is None:
        raise _invalid_credential()
    link = await _locked_link(db, book_id)
    # 初次读取仅定位账本；获取锁后重新确认凭据未被消耗、撤销或替换。
    current = (link.pair_digest if is_pair_code else link.token_digest) if link else None
    if (
        not current
        or not secrets.compare_digest(current, digest)
        or link.creator_id != book.creator_id
    ):
        raise _invalid_credential()
    return book, link


async def redeem_pair_code(db: AsyncSession, body: TripMapLinkRequest) -> dict:
    book, link = await _resolve_locked(db, body.code.get_secret_value(), is_pair_code=True)
    if (
        link.token_digest
        or not link.pair_expires_at
        or link.pair_expires_at <= _utcnow()
    ):
        raise _invalid_credential()
    _check_writable(book)
    _check_range(book)
    await tripmap_qr_store.ensure_no_reservation(db, book.id, book.creator_id, _utcnow())
    if (book.start_date, book.end_date) != (body.start_date, body.end_date):
        raise HTTPException(status_code=409, detail="TripMap 行程与账本的旅行日期不一致")

    token = secrets.token_urlsafe(32)
    link.pair_digest = None
    link.pair_expires_at = None
    link.token_digest = _digest(token)
    link.trip_id = body.trip_id
    link.trip_name = body.trip_name
    link.last_synced_at = None
    await db.flush()
    return {
        "token": token,
        "book_id": book.id,
        "book_title": book.title,
        "start_date": book.start_date,
        "end_date": book.end_date,
    }


async def revoke_by_creator(db: AsyncSession, book_id: int, creator_id: int) -> None:
    book = await _creator_book(db, book_id, creator_id)
    await tripmap_qr_store.invalidate_book_sessions(db, book.id, _utcnow())
    link = await _locked_link(db, book.id)
    if link:
        await db.delete(link)
        await db.flush()


async def revoke_by_token(db: AsyncSession, token: str) -> None:
    book, link = await _resolve_locked(db, token, is_pair_code=False)
    await tripmap_qr_store.invalidate_book_sessions(db, book.id, _utcnow())
    await db.delete(link)
    await db.flush()


def _coordinate(value: float | None) -> Decimal | None:
    # 与数据库 Numeric(10, 7) 精度一致，避免重复快照因浮点舍入被误判为更新。
    return None if value is None else Decimal(str(value)).quantize(Decimal("0.0000001"))


def _schedule_values(stop: TripMapStop) -> dict:
    return {
        "location": stop.location,
        "address": stop.address or "",
        "latitude": _coordinate(stop.latitude),
        "longitude": _coordinate(stop.longitude),
        "date": stop.date,
        "day_of_week": get_day_of_week(stop.date),
        "period": stop.period,
        "start_time": stop.start_time,
        "sort_order": stop.sort_order,
    }


async def sync(db: AsyncSession, token: str, body: TripMapSyncRequest) -> dict:
    book, link = await _resolve_locked(db, token, is_pair_code=False)
    if link.trip_id != body.trip_id:
        raise BadRequestError("行程与此授权不匹配")
    _check_writable(book)
    _check_range(book)
    # 先校验完整快照，再修改行程；不允许因为一条越界记录留下半次导入。
    for stop in body.stops:
        if not book.start_date <= stop.date <= book.end_date:
            raise BadRequestError(f"行程日期须在旅行范围内（{book.start_date} 至 {book.end_date}）")

    trip_key = _digest(body.trip_id)
    existing = (
        await db.execute(
            select(Schedule)
            .where(Schedule.book_id == book.id, Schedule.tripmap_trip_key == trip_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    existing_by_key = {item.tripmap_stop_key: item for item in existing}
    counts = {"created": 0, "updated": 0, "unchanged": 0, "stale": 0}
    seen = set()
    for stop in body.stops:
        stop_key = _digest(stop.external_id)
        seen.add(stop_key)
        values = _schedule_values(stop)
        schedule = existing_by_key.get(stop_key)
        if schedule is None:
            db.add(Schedule(
                book_id=book.id,
                tripmap_trip_key=trip_key,
                tripmap_stop_key=stop_key,
                # User-added notes belong to the ledger and are not synced.
                notes="",
                contributor="TripMap",
                contributor_id=book.creator_id,
                **values,
            ))
            counts["created"] += 1
            continue
        if any(getattr(schedule, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(schedule, key, value)
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1

    # 不删除旧点，保留其 ID 以及由其它业务关联的账单；由用户决定是否清理。
    counts["stale"] = len(set(existing_by_key) - seen)
    link.trip_name = body.trip_name
    link.last_synced_at = _utcnow()
    await db.flush()
    return counts
