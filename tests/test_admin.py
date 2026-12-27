"""管理后台测试（SQLAdmin）。

SQLAdmin 使用自己的 session_maker（连真实引擎），不走测试里回滚的 db_session，
所以 HTTP 层只测登录与鉴权；删除用户、会员升降级、系统配置等业务逻辑直接测服务函数。
"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User
from app.services.admin_service import delete_user, set_user_vip
from app.services.system_service import (
    KEY_ABOUT,
    get_ai_config,
    get_site_config,
    get_uapi_config,
    get_wechat_config,
    mask_api_key,
    set_ai_config,
    set_config_value,
    set_other_emojis,
    set_site_config,
    set_uapi_config,
    set_wechat_config,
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


@pytest.mark.asyncio
async def test_admin_ai_config_persistence_and_key_masking(db_session: AsyncSession):
    """AI 配置保存在数据库 system_configs 中；留空保留原 Key，勾选清空可移除。"""
    assert mask_api_key("") == ""
    assert mask_api_key("12345678") == "****"
    assert mask_api_key("sk-prod1234569a2f") == "sk-p****9a2f"

    default_cfg = await get_ai_config(db_session)
    assert default_cfg["enabled"] is False
    assert default_cfg["api_key"] == ""

    with pytest.raises(BadRequestError):
        await set_ai_config(
            db_session,
            enabled=True,
            api_base_url="ftp://invalid-url",
            api_key="sk-test-123456",
        )

    saved = await set_ai_config(
        db_session,
        enabled=True,
        api_base_url="https://api.deepseek.com/v1",
        api_key="sk-prod1234569a2f",
        text_model="deepseek-chat",
        vision_model="",
        timeout_seconds=200,
    )
    assert saved["enabled"] is True
    assert saved["api_base_url"] == "https://api.deepseek.com/v1"
    assert saved["api_key"] == "sk-prod1234569a2f"
    assert saved["vision_model"] == "deepseek-chat"  # 留空默认复用文本模型
    assert saved["timeout_seconds"] == 120.0  # 自动 clamp 到上限 120s

    # 留空 api_key 保留原有 Key
    updated = await set_ai_config(
        db_session,
        enabled=False,
        api_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key="",
        text_model="qwen-plus",
        vision_model="qwen-vl-plus",
        timeout_seconds=45,
    )
    assert updated["enabled"] is False
    assert updated["api_key"] == "sk-prod1234569a2f"
    assert updated["vision_model"] == "qwen-vl-plus"

    # clear_api_key=True 明确清空 Key
    cleared = await set_ai_config(
        db_session,
        enabled=False,
        api_base_url="https://api.openai.com/v1",
        api_key="",
        clear_api_key=True,
    )
    assert cleared["api_key"] == ""


@pytest.mark.asyncio
async def test_admin_system_page_renders_all_config_forms(client: AsyncClient):
    """登录后访问 /admin/system 可看到全部可视化配置表单。"""
    login_resp = await client.post("/admin/login", data=LOGIN, follow_redirects=False)
    assert login_resp.status_code in (302, 303)

    resp = await client.get("/admin/system")
    assert resp.status_code == 200
    for field in (
        "wechat_app_id",
        "wechat_app_secret",
        "wechat_dev_mode_fallback",
        "ai_enabled",
        "ai_api_base_url",
        "ai_api_key",
        "ai_text_model",
        "ai_vision_model",
        "ai_timeout_seconds",
        "uapi_enabled",
        "uapi_base_url",
        "uapi_token",
        "public_base_url",
        "max_upload_size_mb",
        "微信小程序登录配置",
        "AI 智能记账配置",
        "随机风景封面配置",
        "站点与文件上传配置",
    ):
        assert field in resp.text, f"/admin/system 缺少 {field}"


@pytest.mark.asyncio
async def test_admin_wechat_uapi_site_config_persistence(db_session: AsyncSession):
    """微信、UApi 与站点/上传配置持久化、密钥保留/清空及参数校验。"""
    from app.services.user_service import _exchange_wechat_code

    # 微信：默认允许开发模式
    w_def = await get_wechat_config(db_session)
    assert w_def["dev_mode_fallback"] is True
    assert await _exchange_wechat_code(db_session, "abc") == "dev_openid_abc"

    # 微信：保存凭据、留空保留 Secret、关闭 dev_mode_fallback 后清空会拒绝登录
    w_saved = await set_wechat_config(
        db_session, app_id="wx123", app_secret="sec-1234567890", dev_mode_fallback=False
    )
    assert w_saved["app_id"] == "wx123"
    assert w_saved["app_secret"] == "sec-1234567890"
    w_keep = await set_wechat_config(
        db_session, app_id="wx456", app_secret="", dev_mode_fallback=False
    )
    assert w_keep["app_secret"] == "sec-1234567890"
    w_clear = await set_wechat_config(
        db_session, app_id="", app_secret="", clear_app_secret=True, dev_mode_fallback=False
    )
    assert w_clear["app_secret"] == ""
    with pytest.raises(ValueError):
        await _exchange_wechat_code(db_session, "abc")

    # UApi：URL 校验、留空保留 Token、明确清空
    with pytest.raises(BadRequestError):
        await set_uapi_config(db_session, enabled=True, base_url="ftp://bad")
    u_saved = await set_uapi_config(
        db_session, enabled=True, base_url="https://uapis.cn/", token="tok-abcdef1234"
    )
    assert u_saved["base_url"] == "https://uapis.cn"
    assert u_saved["token"] == "tok-abcdef1234"
    u_keep = await set_uapi_config(
        db_session, enabled=False, base_url="https://uapis.cn", token=""
    )
    assert u_keep["enabled"] is False
    assert u_keep["token"] == "tok-abcdef1234"
    u_clear = await set_uapi_config(
        db_session, enabled=False, base_url="https://uapis.cn", token="", clear_token=True
    )
    assert u_clear["token"] == ""

    # 站点与上传：URL 校验、去除末尾斜杠、大小 clamp
    with pytest.raises(BadRequestError):
        await set_site_config(db_session, public_base_url="not-a-url", max_upload_size_mb=10)
    s_saved = await set_site_config(
        db_session, public_base_url="https://api.example.com/", max_upload_size_mb=999
    )
    assert s_saved["public_base_url"] == "https://api.example.com"
    assert s_saved["max_upload_size_mb"] == 50
    s_loaded = await get_site_config(db_session)
    assert s_loaded == s_saved
