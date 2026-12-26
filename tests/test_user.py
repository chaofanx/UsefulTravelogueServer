"""用户模块测试。"""

import pytest
from httpx2 import AsyncClient


@pytest.mark.asyncio
async def test_login_without_code(client: AsyncClient):
    """测试无效登录请求。"""
    resp = await client.post(
        "/api/v1/user/login",
        json={"code": "", "nickname": "test"},
    )
    assert resp.status_code in (200, 422)


@pytest.mark.asyncio
async def test_get_profile_unauthorized(client: AsyncClient):
    """测试未登录获取用户信息。"""
    resp = await client.get("/api/v1/user/profile")
    assert resp.status_code == 401
