"""管理后台测试。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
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
    """三个后台页面均可正常渲染。"""
    for path in ("/admin/users", "/admin/feedbacks", "/admin/system"):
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
