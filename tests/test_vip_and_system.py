"""VIP 限制与系统配置接口测试。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.user import User


async def _create_user(db: AsyncSession, openid: str, vip: bool = False) -> tuple[User, dict]:
    """创建测试用户并返回 (user, auth headers)。"""
    user = User(openid=openid, nickname=f"测试-{openid}", vip=vip)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_system_about_and_emojis(client: AsyncClient):
    """系统接口无需登录，返回默认关于信息和 emoji 列表。"""
    resp = await client.get("/api/v1/system/about")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert "好用旅记" in body["data"]["about"]

    resp = await client.get("/api/v1/system/emojis")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert isinstance(body["data"]["emojis"], list)
    assert len(body["data"]["emojis"]) > 0


@pytest.mark.asyncio
async def test_normal_user_one_book_limit(client: AsyncClient, db_session: AsyncSession):
    """普通用户仅可创建一个账本，删除后可重新创建。"""
    _, headers = await _create_user(db_session, "normal_book_limit")

    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "账本一"}, headers=headers)
    assert resp.status_code == 200
    book_id = resp.json()["data"]["id"]

    # 第二本被拦截
    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "账本二"}, headers=headers)
    assert resp.status_code == 403

    # 删除后可重新创建
    resp = await client.delete(f"/api/v1/books/{book_id}", headers=headers)
    assert resp.status_code == 200
    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "账本三"}, headers=headers)
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_vip_user_multiple_books(client: AsyncClient, db_session: AsyncSession):
    """高级会员可创建多个账本。"""
    _, headers = await _create_user(db_session, "vip_books", vip=True)

    for title in ("会员账本一", "会员账本二"):
        resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": title}, headers=headers)
        assert resp.status_code == 200


@pytest.mark.asyncio
async def test_bill_vip_features(client: AsyncClient, db_session: AsyncSession):
    """不计入分账与导出为高级会员功能；基础备注已向普通用户开放；其他分类支持自定义 emoji。"""
    _, headers = await _create_user(db_session, "bill_features", vip=False)

    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "测试账本"}, headers=headers)
    book_data = resp.json()["data"]
    book_id = book_data["id"]
    invite_code = book_data["invite_code"]

    base_bill = {"category": "餐饮", "amount": 10.5, "payer": "我"}

    # 普通用户：无备注可记账
    resp = await client.post(f"/api/v1/books/{book_id}/bills", json=base_bill, headers=headers)
    assert resp.status_code == 200

    # 普通用户：带备注也可记账（已放开）
    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={**base_bill, "remark": "好吃"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["remark"] == "好吃"

    # 普通用户：不计入分账仍被拦截
    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={**base_bill, "exclude_from_split": True},
        headers=headers,
    )
    assert resp.status_code == 403

    # 普通用户：导出被拦截
    resp = await client.get(f"/api/v1/books/{book_id}/export", headers=headers)
    assert resp.status_code == 403

    # 高级会员：备注 + 不计入分账 + 自定义 emoji 均可用
    _, vip_headers = await _create_user(db_session, "bill_features_vip", vip=True)
    resp = await client.post(
        f"/api/v1/books/{book_id}/join",
        json={"invite_code": invite_code},
        headers=vip_headers,
    )
    assert resp.status_code == 200
    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={
            "category": "其他",
            "amount": 20,
            "payer": "我",
            "remark": "已私下分账",
            "exclude_from_split": True,
            "icon": "🧳",
        },
        headers=vip_headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["icon"] == "🧳"
    assert data["exclude_from_split"] is True

    # 高级会员：导出可用
    resp = await client.get(f"/api/v1/books/{book_id}/export", headers=vip_headers)
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_exclude_from_split_not_in_settlement(client: AsyncClient, db_session: AsyncSession):
    """不计入分账的账单不参与分账计算。"""
    _, headers = await _create_user(db_session, "settle_exclude", vip=True)

    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "分账测试"}, headers=headers)
    book_id = resp.json()["data"]["id"]
    # 加第二个成员
    resp = await client.post(
        f"/api/v1/books/{book_id}/members", json={"nickname": "同伴"}, headers=headers
    )
    assert resp.status_code == 200

    me = resp.json()  # noqa: F841  保留响应便于调试
    # 一笔正常账单 100，由创建者付款 → 同伴应转 50
    payer = f"测试-settle_exclude"
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 100, "payer": payer},
        headers=headers,
    )
    # 一笔不计入分账的账单 999
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "购物", "amount": 999, "payer": payer, "exclude_from_split": True},
        headers=headers,
    )

    resp = await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)
    assert resp.status_code == 200
    settlements = resp.json()["data"]["settlements"]
    assert len(settlements) == 1
    assert settlements[0]["amount"] == 50.0
