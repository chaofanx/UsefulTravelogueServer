"""行程业务逻辑。"""

from collections import defaultdict

from sqlalchemy import case, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.schedule import Schedule
from app.services.book_service import ensure_book_unlocked, ensure_date_in_book_range
from app.utils.constants import get_day_of_week, today_str


async def get_schedules(db: AsyncSession, book_id: int) -> dict:
    """获取行程列表，按日期分组、按日期降序排列。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。

    Returns:
        包含 groups 和 total 的字典。
    """
    result = await db.execute(
        select(Schedule)
        .where(Schedule.book_id == book_id)
        .order_by(
            desc(Schedule.date),
            case((Schedule.sort_order.is_(None), 1), else_=0),
            Schedule.sort_order,
            Schedule.id,
        )
    )
    schedules = result.scalars().all()

    groups_dict: dict[str, dict] = defaultdict(
        lambda: {"date": "", "day_of_week": "", "schedules": []}
    )

    for s in schedules:
        if not groups_dict[s.date]["date"]:
            groups_dict[s.date]["date"] = s.date
            groups_dict[s.date]["day_of_week"] = s.day_of_week or get_day_of_week(s.date)

        groups_dict[s.date]["schedules"].append(_format_schedule_item(s))

    groups = sorted(
        groups_dict.values(),
        key=lambda g: g["date"],
        reverse=True,
    )

    return {"groups": groups, "total": len(schedules)}


async def create_schedule(
    db: AsyncSession,
    book_id: int,
    location: str,
    contributor: str,
    contributor_id: int | None = None,
    address: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    period: str | None = None,
    notes: str | None = None,
    date: str | None = None,
) -> dict:
    """添加一条行程。

    Args:
        db: 数据库会话。
        book_id: 所属账本 ID。
        location: 目的地名称。
        contributor: 贡献者昵称。
        contributor_id: 贡献者用户 ID。
        address: 详细地址。
        latitude: 纬度。
        longitude: 经度。
        period: 时段。
        notes: 备注。
        date: 日期，默认今天。

    Returns:
        创建后的行程字典。
    """
    date_str = date or today_str()
    await ensure_book_unlocked(db, book_id)
    await ensure_date_in_book_range(db, book_id, date_str)
    schedule = Schedule(
        book_id=book_id,
        location=location,
        address=address or "",
        latitude=latitude,
        longitude=longitude,
        period=period or "全天",
        notes=notes or "",
        date=date_str,
        day_of_week=get_day_of_week(date_str),
        contributor=contributor,
        contributor_id=contributor_id,
    )
    db.add(schedule)
    await db.flush()

    return _format_schedule_item(schedule)


async def update_schedule(
    db: AsyncSession,
    schedule_id: int,
    book_id: int | None = None,
    location: str | None = None,
    address: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    period: str | None = None,
    notes: str | None = None,
    date: str | None = None,
) -> dict:
    """更新行程。

    Args:
        db: 数据库会话。
        schedule_id: 行程 ID。
        book_id: 所属账本 ID；传入时只匹配该账本内的行程（API 层必传，防止跨账本操作）。
        location: 新地点。
        address: 新地址。
        latitude: 新纬度。
        longitude: 新经度。
        period: 新时段。
        notes: 新备注。
        date: 新日期。

    Returns:
        更新后的行程字典。

    Raises:
        LookupError: 行程不存在时抛出。
    """
    query = select(Schedule).where(Schedule.id == schedule_id)
    if book_id is not None:
        query = query.where(Schedule.book_id == book_id)
    result = await db.execute(query)
    schedule = result.scalar_one_or_none()
    if schedule is None:
        raise NotFoundError("行程不存在")

    await ensure_book_unlocked(db, schedule.book_id)

    if location is not None:
        schedule.location = location
    if address is not None:
        schedule.address = address
    if latitude is not None:
        schedule.latitude = latitude
    if longitude is not None:
        schedule.longitude = longitude
    if period is not None:
        schedule.period = period
    if notes is not None:
        schedule.notes = notes
    if date is not None:
        await ensure_date_in_book_range(db, schedule.book_id, date)
        schedule.date = date
        schedule.day_of_week = get_day_of_week(date)

    await db.flush()
    return _format_schedule_item(schedule)


async def delete_schedule(
    db: AsyncSession, schedule_id: int, book_id: int | None = None
) -> None:
    """删除行程。

    Args:
        db: 数据库会话。
        schedule_id: 行程 ID。
        book_id: 所属账本 ID；传入时只匹配该账本内的行程（API 层必传，防止跨账本操作）。

    Raises:
        LookupError: 行程不存在时抛出。
    """
    query = select(Schedule).where(Schedule.id == schedule_id)
    if book_id is not None:
        query = query.where(Schedule.book_id == book_id)
    result = await db.execute(query)
    schedule = result.scalar_one_or_none()
    if schedule is None:
        raise NotFoundError("行程不存在")

    await ensure_book_unlocked(db, schedule.book_id)
    await db.delete(schedule)
    await db.flush()


def _format_schedule_item(schedule: Schedule) -> dict:
    """将 Schedule ORM 对象格式化为前端需要的字典。"""
    return {
        "id": schedule.id,
        "location": schedule.location,
        "address": schedule.address or "",
        "latitude": float(schedule.latitude) if schedule.latitude is not None else None,
        "longitude": float(schedule.longitude) if schedule.longitude is not None else None,
        "period": schedule.period or "全天",
        "notes": schedule.notes or "",
        "date": schedule.date,
        "day_of_week": schedule.day_of_week or "",
        "contributor": schedule.contributor or "",
        "start_time": schedule.start_time,
        "sort_order": schedule.sort_order,
        "tripmap_imported": schedule.tripmap_trip_key is not None,
        "created_at": schedule.created_at,
    }
