"""管理后台测试。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User

AUTH = (settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD)


@pytest.mark.asyncio
async def test_admin_requires_auth(client: AsyncClient):
    """未带 Basic 认证访问后台返回 401。"""
    resp = await client.get("/admin/users")
    assert resp.status_code == 401
    assert "WWW-Authenticate" in resp.headers


@pytest.mark.asyncio
async def test_admin_pages_render(client: AsyncClient):
    """所有后台页面均可正常渲染。"""
    for path in (
        "/admin/users",
        "/admin/bills",
        "/admin/resources",
        "/admin/resources?type=books",
        "/admin/resources?type=members",
        "/admin/feedbacks",
        "/admin/system",
    ):
        resp = await client.get(path, auth=AUTH)
        assert resp.status_code == 200, path
        assert "管理后台" in resp.text


@pytest.mark.asyncio
async def test_admin_toggle_vip_and_delete_user(client: AsyncClient, db_session: AsyncSession):
    """升级会员、删除用户（级联删除无人账本）。"""
    user = User(openid="admin_target", nickname="待删除")
    db_session.add(user)
    await db_session.flush()

    # 升级为高级会员
    resp = await client.post(
        f"/admin/users/{user.id}/vip", data={"vip": 1}, auth=AUTH
    )
    assert resp.status_code == 302
    await db_session.refresh(user)
    assert user.vip is True

    # 该用户创建一个账本
    book = Book(creator_id=user.id, title="孤儿账本")
    db_session.add(book)
    await db_session.flush()
    db_session.add(BookMember(book_id=book.id, user_id=user.id, nickname="待删除", is_creator=True))
    await db_session.flush()
    book_id = book.id
    user_id = user.id

    # 删除用户 → 用户与无人账本一并消失
    resp = await client.post(f"/admin/users/{user_id}/delete", auth=AUTH)
    assert resp.status_code == 302

    assert (await db_session.execute(select(User).where(User.id == user_id))).scalar_one_or_none() is None
    assert (await db_session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_admin_save_system_config(client: AsyncClient):
    """编辑关于信息和 emoji 列表后，小程序接口返回新值。"""
    resp = await client.post(
        "/admin/system/about", data={"about": "全新的关于信息"}, auth=AUTH
    )
    assert resp.status_code == 302
    resp = await client.get("/api/v1/system/about")
    assert resp.json()["data"]["about"] == "全新的关于信息"

    resp = await client.post(
        "/admin/system/emojis", data={"emojis": "🧳 🎒, 🗺️"}, auth=AUTH
    )
    assert resp.status_code == 302
    resp = await client.get("/api/v1/system/emojis")
    assert resp.json()["data"]["emojis"] == ["🧳", "🎒", "🗺️"]


@pytest.mark.asyncio
async def test_admin_users_search_and_sort(client: AsyncClient, db_session: AsyncSession):
    """用户管理支持关键词搜索与排序参数。"""
    db_session.add(User(openid="search_target", nickname="搜索目标"))
    await db_session.flush()

    resp = await client.get("/admin/users", params={"q": "搜索目标"}, auth=AUTH)
    assert resp.status_code == 200
    assert "搜索目标" in resp.text

    resp = await client.get("/admin/users", params={"q": "不存在的关键词"}, auth=AUTH)
    assert resp.status_code == 200
    assert "搜索目标" not in resp.text

    # 排序参数（含非法字段回退）不报错
    for params in (
        {"sort": "created_at", "order": "desc"},
        {"sort": "created_book_count", "order": "asc"},
        {"sort": "not_a_field", "order": "desc"},
    ):
        resp = await client.get("/admin/users", params=params, auth=AUTH)
        assert resp.status_code == 200, params


@pytest.mark.asyncio
async def test_admin_bills_list_detail_delete(client: AsyncClient, db_session: AsyncSession):
    """账单列表展示创建用户，可搜索/排序、查看详情并后台删除。"""
    user = User(openid="bill_owner", nickname="账单主")
    db_session.add(user)
    await db_session.flush()
    book = Book(creator_id=user.id, title="旅行账本")
    db_session.add(book)
    await db_session.flush()
    db_session.add(BookMember(book_id=book.id, user_id=user.id, nickname="账单主", is_creator=True))
    bill = Bill(
        book_id=book.id, category="餐饮", amount=88.5,
        payer="账单主", payer_id=user.id, date="2026-07-25",
        remark="第一顿饭", split_participants=["账单主"],
    )
    db_session.add(bill)
    await db_session.flush()

    # 列表：显示账本、付款人、创建用户
    resp = await client.get("/admin/bills", auth=AUTH)
    assert resp.status_code == 200
    assert "旅行账本" in resp.text and "账单主" in resp.text

    # 搜索：按分类命中 / 不命中
    resp = await client.get("/admin/bills", params={"q": "餐饮"}, auth=AUTH)
    assert "旅行账本" in resp.text
    resp = await client.get("/admin/bills", params={"q": "不存在的关键词"}, auth=AUTH)
    assert "旅行账本" not in resp.text

    # 排序参数不报错
    resp = await client.get("/admin/bills", params={"sort": "amount", "order": "desc"}, auth=AUTH)
    assert resp.status_code == 200

    # 详情页展示全部字段
    resp = await client.get(f"/admin/bills/{bill.id}", auth=AUTH)
    assert resp.status_code == 200
    assert "88.50" in resp.text
    assert "旅行账本" in resp.text and "第一顿饭" in resp.text

    # 不存在的账单详情返回 404
    resp = await client.get("/admin/bills/999999", auth=AUTH)
    assert resp.status_code == 404

    # 后台删除账单
    resp = await client.post(f"/admin/bills/{bill.id}/delete", auth=AUTH)
    assert resp.status_code == 302
    assert (
        await db_session.execute(select(Bill).where(Bill.id == bill.id))
    ).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_admin_resources_user_profile(client: AsyncClient, db_session: AsyncSession):
    """资源管理：编辑与清空用户资料。"""
    user = User(openid="res_user", nickname="旧昵称", avatar="http://a.png", phone="138")
    db_session.add(user)
    await db_session.flush()

    resp = await client.get("/admin/resources", params={"type": "users"}, auth=AUTH)
    assert resp.status_code == 200
    assert "旧昵称" in resp.text

    # 编辑：改昵称与手机号，头像留空即置空
    resp = await client.post(
        f"/admin/resources/users/{user.id}/edit",
        data={"nickname": "新昵称", "avatar": "", "phone": "139"},
        auth=AUTH,
    )
    assert resp.status_code == 302
    await db_session.refresh(user)
    assert user.nickname == "新昵称"
    assert user.avatar is None
    assert user.phone == "139"

    # 清空资料
    resp = await client.post(f"/admin/resources/users/{user.id}/clear", auth=AUTH)
    assert resp.status_code == 302
    await db_session.refresh(user)
    assert user.nickname is None and user.phone is None


@pytest.mark.asyncio
async def test_admin_resources_book_edit_and_delete(client: AsyncClient, db_session: AsyncSession):
    """资源管理：编辑账本、删除账本（级联账单与成员）。"""
    user = User(openid="book_owner", nickname="账本主")
    db_session.add(user)
    await db_session.flush()
    book = Book(creator_id=user.id, title="旧标题")
    db_session.add(book)
    await db_session.flush()
    db_session.add(BookMember(book_id=book.id, user_id=user.id, nickname="账本主", is_creator=True))
    db_session.add(Bill(book_id=book.id, category="交通", amount=20, payer="账本主", date="2026-07-25"))
    await db_session.flush()
    book_id = book.id

    # 编辑账本
    resp = await client.post(
        f"/admin/resources/books/{book_id}/edit",
        data={"title": "新标题", "cover": "http://cover.png", "cover_color": "#FF0000"},
        auth=AUTH,
    )
    assert resp.status_code == 302
    await db_session.refresh(book)
    assert book.title == "新标题"
    assert book.cover == "http://cover.png"
    assert book.cover_color == "#FF0000"

    # 标题为空 → 重定向带回错误提示，不修改
    resp = await client.post(
        f"/admin/resources/books/{book_id}/edit",
        data={"title": "  ", "cover": "", "cover_color": ""},
        auth=AUTH,
    )
    assert resp.status_code == 302
    await db_session.refresh(book)
    assert book.title == "新标题"

    # 删除账本 → 成员与账单级联删除
    resp = await client.post(f"/admin/resources/books/{book_id}/delete", auth=AUTH)
    assert resp.status_code == 302
    assert (
        await db_session.execute(select(Book).where(Book.id == book_id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(BookMember).where(BookMember.book_id == book_id))
    ).scalars().all() == []
    assert (
        await db_session.execute(select(Bill).where(Bill.book_id == book_id))
    ).scalars().all() == []


@pytest.mark.asyncio
async def test_admin_resources_member_edit_and_delete(client: AsyncClient, db_session: AsyncSession):
    """资源管理：编辑成员名片、删除成员（清除账单分摊），创建者不可删除。"""
    user = User(openid="member_owner", nickname="创造者")
    db_session.add(user)
    await db_session.flush()
    book = Book(creator_id=user.id, title="成员账本")
    db_session.add(book)
    await db_session.flush()
    creator = BookMember(book_id=book.id, user_id=user.id, nickname="创造者", is_creator=True)
    member = BookMember(book_id=book.id, nickname="路人")
    to_delete = BookMember(book_id=book.id, nickname="待删")
    db_session.add_all([creator, member, to_delete])
    bill = Bill(
        book_id=book.id, category="餐饮", amount=60, payer="创造者",
        date="2026-07-25", split_participants=["创造者", "待删"],
    )
    db_session.add(bill)
    await db_session.flush()

    # 编辑成员名片
    resp = await client.post(
        f"/admin/resources/members/{member.id}/edit",
        data={"nickname": "新路人", "avatar": "http://m.png", "avatar_color": "#00FF00"},
        auth=AUTH,
    )
    assert resp.status_code == 302
    await db_session.refresh(member)
    assert member.nickname == "新路人"
    assert member.avatar == "http://m.png"
    assert member.avatar_color == "#00FF00"

    # 删除成员 → 账单分摊中移除该昵称
    resp = await client.post(f"/admin/resources/members/{to_delete.id}/delete", auth=AUTH)
    assert resp.status_code == 302
    assert (
        await db_session.execute(select(BookMember).where(BookMember.id == to_delete.id))
    ).scalar_one_or_none() is None
    await db_session.refresh(bill)
    assert bill.split_participants == ["创造者"]

    # 创建者成员不可删除
    resp = await client.post(f"/admin/resources/members/{creator.id}/delete", auth=AUTH)
    assert resp.status_code == 302
    assert (
        await db_session.execute(select(BookMember).where(BookMember.id == creator.id))
    ).scalar_one_or_none() is not None
