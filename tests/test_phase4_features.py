"""Phase 4 功能测试：多模式分摊、公费池、预算/基准币种、锁定、行程关联、行前清单与操作日志。"""

from decimal import Decimal

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.user import User


async def _user(db: AsyncSession, openid: str, nickname: str, vip: bool = True):
    user = User(openid=openid, nickname=nickname, vip=vip)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_multi_mode_split_and_validation(client: AsyncClient, db_session: AsyncSession):
    _, h = await _user(db_session, "p4_split_owner", "甲")
    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-05", "title": "多模式"},
            headers=h,
        )
    ).json()["data"]
    bid = book["id"]
    ma = book["members"][0]["id"]
    mb = (await client.post(f"/api/v1/books/{bid}/members", json={"nickname": "乙"}, headers=h)).json()["data"]["id"]

    # 按金额总和不等于账单总额 → 400
    bad = await client.post(
        f"/api/v1/books/{bid}/bills",
        json={
            "category": "餐饮", "amount": 100, "payer_member_id": ma, "date": "2026-05-01",
            "split_type": "exact", "split_details": {str(ma): 30, str(mb): 50},
        },
        headers=h,
    )
    assert bad.status_code == 400

    # 按金额：甲 30 / 乙 70
    r1 = await client.post(
        f"/api/v1/books/{bid}/bills",
        json={
            "category": "餐饮", "amount": 100, "payer_member_id": ma, "date": "2026-05-01",
            "split_type": "exact", "split_details": {str(ma): 30, str(mb): 70},
        },
        headers=h,
    )
    assert r1.status_code == 200

    # 按份数：甲 2 份 / 乙 1 份，总额 90 → 甲 60 / 乙 30
    r2 = await client.post(
        f"/api/v1/books/{bid}/bills",
        json={
            "category": "交通", "amount": 90, "payer_member_id": ma, "date": "2026-05-02",
            "split_type": "shares", "split_details": {str(ma): 2, str(mb): 1},
        },
        headers=h,
    )
    assert r2.status_code == 200

    # 按比例：甲 25% / 乙 75%，总额 200 → 甲 50 / 乙 150
    r3 = await client.post(
        f"/api/v1/books/{bid}/bills",
        json={
            "category": "住宿", "amount": 200, "payer_member_id": ma, "date": "2026-05-02",
            "split_type": "percentage", "split_details": {str(ma): 25, str(mb): 75},
        },
        headers=h,
    )
    assert r3.status_code == 200

    # 乙应付：70 + 30 + 150 = 250；甲付了 390，应付 140
    stats = (await client.get(f"/api/v1/books/{bid}/statistics", headers=h)).json()["data"]
    by_id = {m["member_id"]: m for m in stats["member_stats"]}
    assert Decimal(str(by_id[mb]["should_pay"])) == Decimal("250.00")
    assert Decimal(str(by_id[ma]["should_pay"])) == Decimal("140.00")
    assert len(stats["daily_stats"]) == 2


@pytest.mark.asyncio
async def test_public_pool_and_budget_and_base_currency(client: AsyncClient, db_session: AsyncSession):
    _, h = await _user(db_session, "p4_pool_owner", "甲")
    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-02", "title": "公费池"},
            headers=h,
        )
    ).json()["data"]
    bid = book["id"]
    ma = book["members"][0]["id"]
    mb = (await client.post(f"/api/v1/books/{bid}/members", json={"nickname": "乙"}, headers=h)).json()["data"]["id"]

    # 更新预算为 500、基准币种 USD、自定义分类
    upd = await client.put(
        f"/api/v1/books/{bid}",
        json={"budget": 500, "base_currency": "USD", "custom_categories": [{"name": "伴手礼", "icon": "🎁"}]},
        headers=h,
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["base_currency"] == "USD"
    assert upd.json()["data"]["budget"] == 500.0

    # 各充值公费 100 USD
    assert (await client.post(f"/api/v1/books/{bid}/pool", json={"member_id": ma, "amount": 100}, headers=h)).status_code == 200
    assert (await client.post(f"/api/v1/books/{bid}/pool", json={"member_id": mb, "amount": 100}, headers=h)).status_code == 200

    # 从公费池支出 16000 JPY (= 100 USD: 1 USD = 8 CNY, 1 JPY = 0.05 CNY)
    pb = await client.post(
        f"/api/v1/books/{bid}/bills",
        json={"category": "伴手礼", "amount": 16000, "currency": "JPY", "date": "2026-05-01", "split_type": "pool"},
        headers=h,
    )
    assert pb.status_code == 200
    assert pb.json()["data"]["amount"] == 100.0
    assert pb.json()["data"]["payer"] == "公费池"

    pool = (await client.get(f"/api/v1/books/{bid}/pool", headers=h)).json()["data"]
    assert pool["total_deposited"] == 200.0
    assert pool["total_spent"] == 100.0
    assert pool["balance"] == 100.0

    stats = (await client.get(f"/api/v1/books/{bid}/statistics", headers=h)).json()["data"]
    assert stats["pool_balance"] == 100.0
    assert stats["budget_used_percent"] == 20.0
    assert stats["daily_average"] == 50.0


@pytest.mark.asyncio
async def test_lock_schedule_link_packing_and_audit(client: AsyncClient, db_session: AsyncSession):
    _, h_owner = await _user(db_session, "p4_gov_owner", "房主")
    _, h_guest = await _user(db_session, "p4_gov_guest", "成员")

    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-05", "title": "治理"},
            headers=h_owner,
        )
    ).json()["data"]
    bid, code = book["id"], book["invite_code"]
    ma = book["members"][0]["id"]
    await client.post(f"/api/v1/books/{bid}/join", json={"invite_code": code}, headers=h_guest)

    # 行程关联账单
    sch = (
        await client.post(
            f"/api/v1/books/{bid}/schedules",
            json={"location": "浅草寺", "date": "2026-05-02"},
            headers=h_owner,
        )
    ).json()["data"]
    bill = (
        await client.post(
            f"/api/v1/books/{bid}/bills",
            json={
                "category": "门票", "amount": 50, "payer_member_id": ma,
                "date": "2026-05-02", "schedule_id": sch["id"], "receipt_image": "/uploads/test.webp",
            },
            headers=h_owner,
        )
    ).json()["data"]
    assert bill["schedule_id"] == sch["id"]
    assert bill["receipt_image"] == "/uploads/test.webp"

    # 行前清单：公共全员可见，个人仅自己可见/可改
    p_shared = (await client.post(f"/api/v1/books/{bid}/packing", json={"title": "插头", "scope": "shared"}, headers=h_owner)).json()["data"]
    p_priv = (await client.post(f"/api/v1/books/{bid}/packing", json={"title": "私人物品", "scope": "personal"}, headers=h_owner)).json()["data"]
    guest_list = (await client.get(f"/api/v1/books/{bid}/packing", headers=h_guest)).json()["data"]["items"]
    assert [i["id"] for i in guest_list] == [p_shared["id"]]
    assert (await client.put(f"/api/v1/books/{bid}/packing/{p_priv['id']}", json={"checked": True}, headers=h_guest)).status_code == 403

    # 锁定：仅创建者可锁；锁后拒绝记账与行程写入
    assert (await client.post(f"/api/v1/books/{bid}/lock", json={"locked": True}, headers=h_guest)).status_code == 403
    assert (await client.post(f"/api/v1/books/{bid}/lock", json={"locked": True}, headers=h_owner)).status_code == 200
    assert (
        await client.post(
            f"/api/v1/books/{bid}/bills",
            json={"category": "餐饮", "amount": 10, "payer_member_id": ma, "date": "2026-05-02"},
            headers=h_owner,
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/books/{bid}/schedules",
            json={"location": "塔", "date": "2026-05-02"},
            headers=h_owner,
        )
    ).status_code == 403

    # 操作动态有记录
    logs = (await client.get(f"/api/v1/books/{bid}/audit-logs", headers=h_owner)).json()["data"]["logs"]
    actions = {l["action"] for l in logs}
    assert "bill_create" in actions and "book_lock" in actions
