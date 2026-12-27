"""账本随机封面测试 — 创建默认封面与管理后台重置封面。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.security import create_access_token
from app.models.book import Book
from app.models.user import User
from app.services import cover_service
from app.services.admin_service import reset_book_cover
from app.services.system_service import set_site_config, set_uapi_config

# 导入时绑定原始函数（conftest 的 autouse fixture 会将模块属性桩掉，
# 服务级测试需要用原始实现）
_real_fetch = cover_service.fetch_random_landscape_cover


async def _create_user(db: AsyncSession, openid: str) -> tuple[User, dict]:
    """创建测试用户并返回 (user, auth headers)。"""
    user = User(openid=openid, nickname=f"测试-{openid}")
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_create_book_default_random_cover(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """创建账本未上传封面时，默认使用随机风景图（绝对 URL）。"""

    async def _fake_fetch(*args, **kwargs) -> str:
        return "/uploads/random-cover.jpg"

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _fake_fetch
    )
    _, headers = await _create_user(db_session, "cover_default")

    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "默认封面"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["cover"] == "http://test/uploads/random-cover.jpg"


@pytest.mark.asyncio
async def test_create_book_manual_cover_kept(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """用户手动上传的封面保持原样，不触发随机封面。"""

    async def _should_not_be_called(*args, **kwargs) -> str:
        raise AssertionError("不应请求随机封面")

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _should_not_be_called
    )
    _, headers = await _create_user(db_session, "cover_manual")

    resp = await client.post(
        "/api/v1/books",
        json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "手动封面", "cover": "http://example.com/my-cover.png"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["cover"] == "http://example.com/my-cover.png"


@pytest.mark.asyncio
async def test_create_book_cover_fetch_failure_degrades(
    client: AsyncClient, db_session: AsyncSession
):
    """随机封面获取失败时静默降级为空封面，不影响创建。"""
    _, headers = await _create_user(db_session, "cover_degrade")

    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "降级封面"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["cover"] == ""


@pytest.mark.asyncio
async def test_reset_book_cover_service(db_session: AsyncSession):
    """后台「重置为随机封面」动作调用的服务：更新封面，账本不存在时抛 NotFoundError。"""
    user = User(openid="cover_reset_owner", nickname="账本主")
    db_session.add(user)
    await db_session.flush()
    book = Book(creator_id=user.id, title="重置封面账本", cover="http://old.png")
    db_session.add(book)
    await db_session.flush()

    await reset_book_cover(db_session, book.id, "http://test/uploads/reset-cover.jpg")
    await db_session.refresh(book)
    assert book.cover == "http://test/uploads/reset-cover.jpg"

    with pytest.raises(NotFoundError):
        await reset_book_cover(db_session, 999999, "http://test/x.jpg")


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_without_token(db_session: AsyncSession):
    """未配置 UApi Token 或未启用时直接返回空字符串。"""
    await set_uapi_config(
        db_session, enabled=True, base_url="https://uapis.cn", token="", clear_token=True
    )
    assert await _real_fetch(db_session) == ""

    await set_uapi_config(
        db_session, enabled=False, base_url="https://uapis.cn", token="fake-token"
    )
    assert await _real_fetch(db_session) == ""


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_saves_file(
    db_session: AsyncSession, tmp_path, monkeypatch
):
    """下载成功时图片写入上传目录并返回相对路径；absolutize_url 优先使用后台 public_base_url。"""
    await set_uapi_config(
        db_session, enabled=True, base_url="https://uapis.cn", token="fake-token"
    )
    await set_site_config(db_session, public_base_url="https://cdn.example.com/", max_upload_size_mb=10)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))

    async def _fake_download(*args, **kwargs):
        return (b"\xff\xd8fake-jpeg-bytes", ".jpg")

    monkeypatch.setattr(cover_service, "_download_random_landscape", _fake_download)

    rel_path = await _real_fetch(db_session)
    assert rel_path.startswith("/uploads/")
    assert rel_path.endswith(".jpg")
    saved = tmp_path / rel_path.removeprefix("/uploads/")
    assert saved.read_bytes() == b"\xff\xd8fake-jpeg-bytes"

    class _DummyReq:
        base_url = "http://internal:8000/"

    assert (
        cover_service.absolutize_url(_DummyReq(), rel_path, "https://cdn.example.com")
        == f"https://cdn.example.com{rel_path}"
    )


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_download_failure(
    db_session: AsyncSession, monkeypatch
):
    """下载抛异常时返回空字符串（静默降级）。"""
    await set_uapi_config(
        db_session, enabled=True, base_url="https://uapis.cn", token="fake-token"
    )

    async def _boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(cover_service, "_download_random_landscape", _boom)
    assert await _real_fetch(db_session) == ""
