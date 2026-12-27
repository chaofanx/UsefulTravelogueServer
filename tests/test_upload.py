"""文件上传接口测试（Pillow 校验、缩放与 WebP 转码）。"""

import base64
from io import BytesIO

import pytest
from httpx2 import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token
from app.models.user import User

# 1x1 像素 PNG
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _make_png(width: int, height: int) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color=(56, 193, 114)).save(buf, format="PNG")
    return buf.getvalue()


async def _create_user(db: AsyncSession, openid: str) -> dict:
    """创建测试用户并返回 auth headers。"""
    user = User(openid=openid, nickname=f"测试-{openid}")
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_upload_unauthorized(client: AsyncClient):
    """未登录上传返回 401。"""
    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("a.png", PNG_BYTES, "image/png")},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_upload_image_and_access(client: AsyncClient, db_session: AsyncSession):
    """登录用户上传图片成功，转为 WebP 且返回的 URL 可访问到合法 WebP。"""
    headers = await _create_user(db_session, "upload_ok")

    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("avatar.png", PNG_BYTES, "image/png")},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    url = body["data"]["url"]
    assert url.startswith("/uploads/")
    assert url.endswith(".webp")

    resp = await client.get(url)
    assert resp.status_code == 200
    with Image.open(BytesIO(resp.content)) as img:
        assert img.format == "WEBP"
        assert img.size == (1, 1)

    (settings.upload_path / url.removeprefix("/uploads/")).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_upload_large_image_resized(client: AsyncClient, db_session: AsyncSession):
    """超大图自动按比例缩放到最大边长 <= 1600px。"""
    headers = await _create_user(db_session, "upload_resize")
    large_png = _make_png(2400, 1200)

    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("big.png", large_png, "image/png")},
        headers=headers,
    )
    assert resp.status_code == 200
    url = resp.json()["data"]["url"]
    fetched = await client.get(url)
    with Image.open(BytesIO(fetched.content)) as img:
        assert img.format == "WEBP"
        assert max(img.size) == 1600
        assert img.size == (1600, 800)

    (settings.upload_path / url.removeprefix("/uploads/")).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_upload_reject_non_image(client: AsyncClient, db_session: AsyncSession):
    """非图片扩展名与伪造扩展名的非图片内容均被拒绝（400）。"""
    headers = await _create_user(db_session, "upload_bad")

    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("evil.txt", b"hello", "text/plain")},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == 400

    # 伪造扩展名为 .png 但内容不是图片
    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("fake.png", b"not actually an image", "image/png")},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == 400


@pytest.mark.asyncio
async def test_upload_respects_db_max_upload_size_mb(
    client: AsyncClient, db_session: AsyncSession
):
    """上传大小限制读取后台 site_config 配置。"""
    from app.services.system_service import set_site_config

    headers = await _create_user(db_session, "upload_limit")
    await set_site_config(db_session, max_upload_size_mb=1)

    oversized = b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024 + 16)
    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("big.png", oversized, "image/png")},
        headers=headers,
    )
    assert resp.status_code == 400
    assert "1MB" in resp.json()["message"]
