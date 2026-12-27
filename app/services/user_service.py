"""用户业务逻辑。"""

import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User
from app.services.member_identity import (
    bill_participant_ids,
    bill_payer_id,
    unique_name_map,
)
from app.services.settlement_service import CENT, ZERO, compute_bill_shares
from app.services.system_service import get_wechat_config
from app.utils.constants import get_color_for_category, get_icon_for_category


async def wechat_login(
    db: AsyncSession,
    code: str,
    nickname: str | None = None,
    avatar: str | None = None,
) -> tuple[str, User]:
    """微信登录：通过 code 换取 openid，自动创建或更新用户。

    Args:
        db: 数据库会话。
        code: wx.login() 返回的临时凭证。
        nickname: 用户昵称。
        avatar: 用户头像 URL。

    Returns:
        (JWT token, User) 元组。

    Raises:
        ValueError: 微信 API 调用失败时抛出。
    """
    # 1. 通过微信 API 用 code 换取 openid
    openid = await _exchange_wechat_code(db, code)

    # 2. 查找或创建用户
    result = await db.execute(select(User).where(User.openid == openid))
    user = result.scalar_one_or_none()

    if user is None:
        user = User(
            openid=openid,
            nickname=nickname,
            avatar=avatar,
        )
        db.add(user)
        await db.flush()
    else:
        # 更新用户信息（如果提供了新的）
        if nickname is not None and nickname != user.nickname:
            user.nickname = nickname
        if avatar is not None and avatar != user.avatar:
            user.avatar = avatar

    # 3. 生成 JWT
    token = create_access_token(data={"user_id": user.id})

    return token, user


async def get_user_profile(db: AsyncSession, user: User) -> dict:
    """获取用户个人资料（含账本数量）。

    Args:
        db: 数据库会话。
        user: 当前用户。

    Returns:
        包含 profile 字段和 book_count 的字典。
    """
    # 统计用户参与的活跃账本数量
    count_result = await db.execute(
        select(func.count(BookMember.id)).where(
            BookMember.user_id == user.id,
            BookMember.is_active.is_(True),
        )
    )
    book_count = count_result.scalar() or 0

    return {
        "id": user.id,
        "nickname": user.nickname,
        "avatar": user.avatar,
        "phone": user.phone or "",
        "vip": user.vip,
        "book_count": book_count,
        "created_at": user.created_at,
    }


async def update_user_profile(
    db: AsyncSession, user: User, nickname: str | None = None, avatar: str | None = None
) -> dict:
    """更新用户个人资料。

    Args:
        db: 数据库会话。
        user: 当前用户。
        nickname: 新昵称。
        avatar: 新头像。

    Returns:
        更新后的 profile 字典。
    """
    if nickname is not None:
        user.nickname = nickname
    if avatar is not None:
        user.avatar = avatar

    await db.flush()
    return await get_user_profile(db, user)


async def get_user_statistics(db: AsyncSession, user: User) -> dict:
    """汇总当前用户在全部参与账本中的出行天数、个人支出、分类与年度统计。"""
    my_memberships = (
        await db.execute(
            select(BookMember.book_id, BookMember.id).where(
                BookMember.user_id == user.id,
                BookMember.is_active.is_(True),
            )
        )
    ).all()
    if not my_memberships:
        return {
            "book_count": 0,
            "total_days": 0,
            "total_paid": 0.0,
            "total_should_pay": 0.0,
            "bill_count": 0,
            "categories": [],
            "yearly_stats": [],
        }

    my_member_by_book = {book_id: member_id for book_id, member_id in my_memberships}
    book_ids = list(my_member_by_book.keys())

    books = list(
        (await db.execute(select(Book).where(Book.id.in_(book_ids)))).scalars().all()
    )
    book_map = {b.id: b for b in books}

    all_members = list(
        (
            await db.execute(
                select(BookMember)
                .where(BookMember.book_id.in_(book_ids))
                .order_by(BookMember.id)
            )
        ).scalars().all()
    )
    members_by_book: dict[int, list[BookMember]] = defaultdict(list)
    for m in all_members:
        members_by_book[m.book_id].append(m)

    bills = list(
        (await db.execute(select(Bill).where(Bill.book_id.in_(book_ids)))).scalars().all()
    )

    total_days = 0
    year_books: dict[str, set[int]] = defaultdict(set)
    for b in books:
        if b.start_date and b.end_date:
            try:
                s = dt.date.fromisoformat(b.start_date)
                e = dt.date.fromisoformat(b.end_date)
                if e >= s:
                    total_days += (e - s).days + 1
            except ValueError:
                pass
        if b.start_date and len(b.start_date) >= 4:
            year_books[b.start_date[:4]].add(b.id)

    name_maps = {bid: unique_name_map(ms) for bid, ms in members_by_book.items()}

    total_paid = ZERO
    total_should_pay = ZERO
    bill_count = 0
    category_map: dict[str, dict] = defaultdict(
        lambda: {"name": "", "icon": "", "icon_color": "", "value": ZERO, "count": 0}
    )
    year_amount: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for bill in bills:
        my_id = my_member_by_book.get(bill.book_id)
        if my_id is None:
            continue
        amt = Decimal(str(bill.amount)).quantize(CENT, rounding=ROUND_HALF_UP)
        n_map = name_maps.get(bill.book_id, {})
        payer_id = bill_payer_id(bill, n_map)
        is_payer = payer_id == my_id

        my_cost = ZERO
        involved = is_payer
        if bill.exclude_from_split:
            if is_payer:
                my_cost = amt
        else:
            shares = compute_bill_shares(
                bill, members_by_book.get(bill.book_id, []), n_map
            )
            if my_id in shares:
                my_cost = shares[my_id]
                involved = True

        if is_payer:
            total_paid += amt
        if my_cost > ZERO:
            total_should_pay += my_cost
            cat = bill.category
            category_map[cat]["name"] = cat
            category_map[cat]["icon"] = get_icon_for_category(cat)
            category_map[cat]["icon_color"] = get_color_for_category(cat)
            category_map[cat]["value"] += my_cost
            category_map[cat]["count"] += 1
            book_obj = book_map.get(bill.book_id)
            yr = ((book_obj.start_date if book_obj else "") or bill.date or "")[:4]
            if yr.isdigit():
                year_amount[yr] += my_cost
                year_books[yr].add(bill.book_id)
        if involved:
            bill_count += 1

    categories = []
    for cat_data in category_map.values():
        val = cat_data["value"].quantize(CENT)
        pct = (
            (val / total_should_pay * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            if total_should_pay > ZERO
            else Decimal("0.0")
        )
        categories.append({
            "name": cat_data["name"],
            "icon": cat_data["icon"],
            "icon_color": cat_data["icon_color"],
            "value": float(val),
            "percent": float(pct),
            "count": cat_data["count"],
        })
    categories.sort(key=lambda c: c["value"], reverse=True)

    all_years = sorted(set(year_books.keys()) | set(year_amount.keys()))
    yearly_stats = [
        {
            "year": yr,
            "book_count": len(year_books.get(yr, set())),
            "total_amount": float(year_amount.get(yr, ZERO).quantize(CENT)),
        }
        for yr in all_years
    ]

    return {
        "book_count": len(books),
        "total_days": total_days,
        "total_paid": float(total_paid.quantize(CENT)),
        "total_should_pay": float(total_should_pay.quantize(CENT)),
        "bill_count": bill_count,
        "categories": categories,
        "yearly_stats": yearly_stats,
    }


async def _exchange_wechat_code(db: AsyncSession, code: str) -> str:
    """通过微信 code2session 接口换取 openid。

    从数据库 system_configs 读取微信 AppID/AppSecret；
    未配置且开启 dev_mode_fallback 时使用 dev_openid_{code} 作为开发模式 openid。
    """
    wechat_cfg = await get_wechat_config(db)
    app_id = wechat_cfg["app_id"]
    app_secret = wechat_cfg["app_secret"]
    if not app_id or not app_secret:
        if wechat_cfg["dev_mode_fallback"]:
            return f"dev_openid_{code}"
        raise ValueError("微信小程序登录尚未配置 AppID/AppSecret，请联系管理员在后台设置")

    import httpx2 as httpx

    url = "https://api.weixin.qq.com/sns/jscode2session"
    params = {
        "appid": app_id,
        "secret": app_secret,
        "js_code": code,
        "grant_type": "authorization_code",
    }

    async with httpx.AsyncClient() as client:
        resp = await client.get(url, params=params)
        data = resp.json()

    if "errcode" in data and data["errcode"] != 0:
        raise ValueError(f"微信登录失败: {data.get('errmsg', '未知错误')} (code={data['errcode']})")

    openid: str = data.get("openid", "")
    if not openid:
        raise ValueError("微信登录失败: 未能获取 openid")

    return openid
