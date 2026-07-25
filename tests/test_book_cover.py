"""账本随机封面测试 — 创建默认封面与管理后台重置封面。"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token
from app.models.book import Book
from app.models.user import User
from app.services import cover_service

# 导入时绑定原始函数（conftest 的 autouse fixture 会将模块属性桩掉，
# 服务级测试需要用原始实现）
_real_fetch = cover_service.fetch_random_landscape_cover

AUTH = (settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD)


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

    async def _fake_fetch() -> str:
        return "/uploads/random-cover.jpg"

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _fake_fetch
    )
    _, headers = await _create_user(db_session, "cover_default")

    resp = await client.post("/api/v1/books", json={"title": "默认封面"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["cover"] == "http://test/uploads/random-cover.jpg"


@pytest.mark.asyncio
async def test_create_book_manual_cover_kept(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """用户手动上传的封面保持原样，不触发随机封面。"""

    async def _should_not_be_called() -> str:
        raise AssertionError("不应请求随机封面")

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _should_not_be_called
    )
    _, headers = await _create_user(db_session, "cover_manual")

    resp = await client.post(
        "/api/v1/books",
        json={"title": "手动封面", "cover": "http://example.com/my-cover.png"},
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

    resp = await client.post("/api/v1/books", json={"title": "降级封面"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["data"]["cover"] == ""


@pytest.mark.asyncio
async def test_admin_reset_book_cover(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """管理后台可将账本封面重置为随机风景图；获取失败时封面不变。"""

    async def _fake_fetch() -> str:
        return "/uploads/reset-cover.jpg"

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _fake_fetch
    )
    user = User(openid="cover_reset_owner", nickname="账本主")
    db_session.add(user)
    await db_session.flush()
    book = Book(creator_id=user.id, title="重置封面账本", cover="http://old.png")
    db_session.add(book)
    await db_session.flush()
    book_id = book.id

    # 未认证 → 401
    resp = await client.post(f"/admin/resources/books/{book_id}/reset-cover")
    assert resp.status_code == 401

    # 重置成功 → 302 且封面更新
    resp = await client.post(f"/admin/resources/books/{book_id}/reset-cover", auth=AUTH)
    assert resp.status_code == 302
    await db_session.refresh(book)
    assert book.cover == "http://test/uploads/reset-cover.jpg"

    # 获取随机封面失败 → 302 带提示，封面不变
    async def _fail_fetch() -> str:
        return ""

    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _fail_fetch
    )
    resp = await client.post(f"/admin/resources/books/{book_id}/reset-cover", auth=AUTH)
    assert resp.status_code == 302
    await db_session.refresh(book)
    assert book.cover == "http://test/uploads/reset-cover.jpg"

    # 账本不存在 → 404
    monkeypatch.setattr(
        cover_service, "fetch_random_landscape_cover", _fake_fetch
    )
    resp = await client.post("/admin/resources/books/999999/reset-cover", auth=AUTH)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_without_token(monkeypatch):
    """未配置 UAPI_TOKEN 时直接返回空字符串。"""
    monkeypatch.setattr(settings, "UAPI_TOKEN", "")
    assert await _real_fetch() == ""


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_saves_file(tmp_path, monkeypatch):
    """下载成功时图片写入上传目录并返回相对路径。"""
    monkeypatch.setattr(settings, "UAPI_TOKEN", "fake-token")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(
        cover_service,
        "_download_random_landscape",
        lambda: (b"\xff\xd8fake-jpeg-bytes", ".jpg"),
    )

    rel_path = await _real_fetch()
    assert rel_path.startswith("/uploads/")
    assert rel_path.endswith(".jpg")
    saved = tmp_path / rel_path.removeprefix("/uploads/")
    assert saved.read_bytes() == b"\xff\xd8fake-jpeg-bytes"


@pytest.mark.asyncio
async def test_fetch_random_landscape_cover_download_failure(monkeypatch):
    """下载抛异常时返回空字符串（静默降级）。"""
    monkeypatch.setattr(settings, "UAPI_TOKEN", "fake-token")

    def _boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(cover_service, "_download_random_landscape", _boom)
    assert await _real_fetch() == ""
