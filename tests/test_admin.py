"""管理后台测试（SQLAdmin）。

SQLAdmin 使用自己的 session_maker（连真实引擎），不走测试里回滚的 db_session，
所以 HTTP 层只测登录与鉴权；删除用户、会员升降级、系统配置等业务逻辑直接测服务函数。
"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User
from app.services.admin_service import delete_user, set_user_vip
from app.services.system_service import (
    KEY_ABOUT,
    set_config_value,
    set_other_emojis,
)

LOGIN = {"username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD}


@pytest.mark.asyncio
async def test_admin_requires_login(client: AsyncClient):
    """未登录访问后台任何页面都被重定向到登录页。"""
    for path in ("/admin/", "/admin/user/list", "/admin/book/list", "/admin/system"):
        resp = await client.get(path, follow_redirects=False)
        assert resp.status_code in (302, 303, 307), path
        assert "/admin/login" in resp.headers["location"], path


@pytest.mark.asyncio
async def test_admin_login_page_and_credentials(client: AsyncClient):
    resp = await client.get("/admin/login")
    assert resp.status_code == 200
    assert "好用旅记" in resp.text

    # 错误密码 → 留在登录页
    resp = await client.post(
        "/admin/login",
        data={"username": settings.ADMIN_USERNAME, "password": "wrong-password"},
        follow_redirects=False,
    )
    assert resp.status_code == 400

    # 正确账号密码 → 重定向离开登录页，Session cookie 已写入
    resp = await client.post("/admin/login", data=LOGIN, follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert "/admin/login" not in resp.headers["location"]
    assert "session" in resp.cookies or "session" in client.cookies


@pytest.mark.asyncio
async def test_admin_set_user_vip(db_session: AsyncSession):
    user = User(openid="admin_vip_target", nickname="待升级")
    db_session.add(user)
    await db_session.flush()

    await set_user_vip(db_session, user.id, True)
    await db_session.refresh(user)
    assert user.vip is True

    await set_user_vip(db_session, user.id, False)
    await db_session.refresh(user)
    assert user.vip is False

    with pytest.raises(NotFoundError):
        await set_user_vip(db_session, 999999, True)


@pytest.mark.asyncio
async def test_admin_delete_user_cascades(db_session: AsyncSession):
    """删除用户：无人账本整本删除；仍有其他注册用户的账本转移创建者。"""
    owner = User(openid="del_owner", nickname="将被删除")
    other = User(openid="del_other", nickname="留下的人")
    db_session.add_all([owner, other])
    await db_session.flush()

    orphan = Book(creator_id=owner.id, title="孤儿账本")
    shared = Book(creator_id=owner.id, title="共享账本")
    db_session.add_all([orphan, shared])
    await db_session.flush()
    db_session.add_all([
        BookMember(book_id=orphan.id, user_id=owner.id, nickname="将被删除", is_creator=True),
        BookMember(book_id=shared.id, user_id=owner.id, nickname="将被删除", is_creator=True),
        BookMember(book_id=shared.id, user_id=other.id, nickname="留下的人"),
    ])
    await db_session.flush()
    owner_id, orphan_id, shared_id, other_id = owner.id, orphan.id, shared.id, other.id

    await delete_user(db_session, owner_id)

    assert (await db_session.execute(select(User).where(User.id == owner_id))).scalar_one_or_none() is None
    assert (await db_session.execute(select(Book).where(Book.id == orphan_id))).scalar_one_or_none() is None
    kept = (await db_session.execute(select(Book).where(Book.id == shared_id))).scalar_one()
    await db_session.refresh(kept)
    assert kept.creator_id == other_id

    with pytest.raises(NotFoundError):
        await delete_user(db_session, owner_id)


@pytest.mark.asyncio
async def test_system_config_reflected_in_miniapp_api(
    client: AsyncClient, db_session: AsyncSession
):
    """后台保存的关于信息和 emoji 列表，小程序接口读到新值。"""
    await set_config_value(db_session, KEY_ABOUT, "全新的关于信息")
    resp = await client.get("/api/v1/system/about")
    assert resp.json()["data"]["about"] == "全新的关于信息"

    await set_other_emojis(db_session, ["🧳", "🎒", "🗺️"])
    resp = await client.get("/api/v1/system/emojis")
    assert resp.json()["data"]["emojis"] == ["🧳", "🎒", "🗺️"]
