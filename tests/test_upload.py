"""文件上传接口测试。"""

import base64

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token
from app.models.user import User

# 1x1 像素 PNG
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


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
    """登录用户上传图片成功，返回的 URL 可直接访问到相同内容。"""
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
    assert url.endswith(".png")

    # 通过 StaticFiles 挂载访问，内容一致
    resp = await client.get(url)
    assert resp.status_code == 200
    assert resp.content == PNG_BYTES

    # 清理测试产生的文件
    (settings.upload_path / url.removeprefix("/uploads/")).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_upload_reject_non_image(client: AsyncClient, db_session: AsyncSession):
    """非图片扩展名被拒绝（400）。"""
    headers = await _create_user(db_session, "upload_bad")

    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("evil.txt", b"hello", "text/plain")},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == 400
