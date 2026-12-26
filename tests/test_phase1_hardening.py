"""Phase 1 安全、精度、分页、软删除、汇率 DB 兜底与限流专项测试。"""

from decimal import Decimal

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token
from app.models.user import User
from app.services import exchange_rate_service as rate_svc
from app.services.settlement_service import split_equal_cents


async def _user(db: AsyncSession, openid: str, nickname: str | None = None, vip: bool = True):
    user = User(openid=openid, nickname=nickname or openid, vip=vip)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_invite_code_security_and_reset(client: AsyncClient, db_session: AsyncSession):
    _, owner = await _user(db_session, "p1_inv_owner")
    _, guest = await _user(db_session, "p1_inv_guest")

    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-01-01", "end_date": "2026-12-31", "title": "邀请码"},
            headers=owner,
        )
    ).json()["data"]
    book_id = book["id"]
    old_code = book["invite_code"]
    assert old_code

    # 无码或错码禁止加入
    assert (await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": "bad"}, headers=guest)).status_code == 403
    assert (await client.post(f"/api/v1/books/{book_id}/join", headers=guest)).status_code == 422

    # 非创建者不能重置邀请码
    reset_resp = await client.post(f"/api/v1/books/{book_id}/invite-code/reset", headers=guest)
    assert reset_resp.status_code == 403

    # 创建者重置后旧码失效，新码可用
    new_code = (
        await client.post(f"/api/v1/books/{book_id}/invite-code/reset", headers=owner)
    ).json()["data"]["invite_code"]
    assert new_code != old_code
    assert (
        await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": old_code}, headers=guest)
    ).status_code == 403
    assert (
        await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": new_code}, headers=guest)
    ).status_code == 200


@pytest.mark.asyncio
async def test_member_leave_reactivate_and_creator_only_remove(
    client: AsyncClient, db_session: AsyncSession
):
    _, owner = await _user(db_session, "p1_leave_owner", "房主")
    _, guest = await _user(db_session, "p1_leave_guest", "成员A")
    _, other = await _user(db_session, "p1_leave_other", "成员B")

    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-01-01", "end_date": "2026-12-31", "title": "退出"},
            headers=owner,
        )
    ).json()["data"]
    book_id, code = book["id"], book["invite_code"]

    m_a = (
        await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": code}, headers=guest)
    ).json()["data"]["id"]
    m_b = (
        await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": code}, headers=other)
    ).json()["data"]["id"]

    # 普通成员不能移除他人
    assert (await client.delete(f"/api/v1/books/{book_id}/members/{m_b}", headers=guest)).status_code == 403
    # 创建者不能退出
    assert (await client.post(f"/api/v1/books/{book_id}/leave", headers=owner)).status_code == 400

    # 记一笔涉及成员 A 的账单
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 100, "payer_member_id": m_a, "split_member_ids": [m_a, m_b]},
        headers=owner,
    )

    # 成员 A 主动退出 → 软删除后失去访问权，但历史账单保留
    assert (await client.post(f"/api/v1/books/{book_id}/leave", headers=guest)).status_code == 200
    assert (await client.get(f"/api/v1/books/{book_id}/bills", headers=guest)).status_code == 403

    # 成员 A 重新凭邀请码加入 → 激活原成员 ID
    rejoined = (
        await client.post(f"/api/v1/books/{book_id}/join", json={"invite_code": code}, headers=guest)
    ).json()["data"]
    assert rejoined["id"] == m_a
    assert (await client.get(f"/api/v1/books/{book_id}/bills", headers=guest)).status_code == 200


@pytest.mark.asyncio
async def test_decimal_settlement_zero_cent_drift(client: AsyncClient, db_session: AsyncSession):
    shares = split_equal_cents(Decimal("100.00"), [1, 2, 3])
    assert sum(shares.values()) == Decimal("100.00")
    assert sorted(shares.values()) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]

    _, owner = await _user(db_session, "p1_dec_owner", "甲")
    book_id = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-01-01", "end_date": "2026-12-31", "title": "平账"},
            headers=owner,
        )
    ).json()["data"]["id"]
    await client.post(f"/api/v1/books/{book_id}/members", json={"nickname": "乙"}, headers=owner)
    await client.post(f"/api/v1/books/{book_id}/members", json={"nickname": "丙"}, headers=owner)

    for _ in range(3):
        await client.post(
            f"/api/v1/books/{book_id}/bills",
            json={"category": "餐饮", "amount": 100.00, "payer": "甲"},
            headers=owner,
        )

    stats = (await client.get(f"/api/v1/books/{book_id}/statistics", headers=owner)).json()["data"]
    total_paid = sum(Decimal(str(m["paid"])) for m in stats["member_stats"])
    total_should = sum(Decimal(str(m["should_pay"])) for m in stats["member_stats"])
    assert total_paid == total_should == Decimal("300.00")


@pytest.mark.asyncio
async def test_statistics_strict_member_id_and_user_id(client: AsyncClient, db_session: AsyncSession):
    u1, h1 = await _user(db_session, "p1_uid_1", "用户一")
    u2, h2 = await _user(db_session, "p1_uid_2", "用户二")
    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-01-01", "end_date": "2026-12-31", "title": "ID分离"},
            headers=h1,
        )
    ).json()["data"]
    book_id = book["id"]
    await client.post(
        f"/api/v1/books/{book_id}/join",
        json={"invite_code": book["invite_code"]},
        headers=h2,
    )
    stats = (await client.get(f"/api/v1/books/{book_id}/statistics", headers=h2)).json()["data"]
    assert stats["current_user_stats"]["user_id"] == u2.id
    assert stats["current_user_stats"]["member_id"] != u1.id or u2.id == stats["current_user_stats"]["member_id"]
    for ms in stats["member_stats"]:
        assert "user_id" in ms and "member_id" in ms


@pytest.mark.asyncio
async def test_bill_pagination_metadata(client: AsyncClient, db_session: AsyncSession):
    user, headers = await _user(db_session, "p1_page", "分页")
    book_id = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-01-01", "end_date": "2026-12-31", "title": "分页"},
            headers=headers,
        )
    ).json()["data"]["id"]
    for i in range(5):
        await client.post(
            f"/api/v1/books/{book_id}/bills",
            json={"category": "餐饮", "amount": 10 + i, "payer": user.nickname},
            headers=headers,
        )

    p1 = (await client.get(f"/api/v1/books/{book_id}/bills?page=1&size=2", headers=headers)).json()["data"]
    assert p1["total"] == 5
    assert p1["page"] == 1
    assert p1["size"] == 2
    assert p1["has_more"] is True

    p3 = (await client.get(f"/api/v1/books/{book_id}/bills?page=3&size=2", headers=headers)).json()["data"]
    assert p3["total"] == 5
    assert p3["has_more"] is False


@pytest.mark.asyncio
async def test_exchange_rate_db_fallback(client: AsyncClient, monkeypatch):
    # 首次成功拉取写入 DB 快照
    resp = await client.get("/api/v1/system/exchange-rates")
    assert resp.status_code == 200

    # 清空内存缓存并模拟外网故障 → 应从 DB 兜底恢复
    monkeypatch.setattr(rate_svc, "_cache", {"rates": None, "updated_at": "", "fetched_at": 0.0})

    async def _boom() -> dict:
        raise RuntimeError("network down")

    monkeypatch.setattr(rate_svc, "_fetch_rates", _boom)
    resp = await client.get("/api/v1/system/exchange-rates")
    assert resp.status_code == 200
    codes = {c["code"] for c in resp.json()["data"]["currencies"]}
    assert "JPY" in codes and "USD" in codes


def test_validate_production_secrets():
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(DEBUG=False, JWT_SECRET_KEY="change-me-to-a-random-jwt-secret-key", ADMIN_PASSWORD="safe").validate_production_secrets()
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        Settings(DEBUG=False, JWT_SECRET_KEY="a-very-secure-secret", ADMIN_PASSWORD="admin123").validate_production_secrets()
    # DEBUG=True 不拦截
    Settings(DEBUG=True, JWT_SECRET_KEY="change-me-to-a-random-jwt-secret-key", ADMIN_PASSWORD="admin123").validate_production_secrets()


@pytest.mark.asyncio
async def test_rate_limiter_returns_429(client: AsyncClient, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "WECHAT_APP_ID", "")
    monkeypatch.setattr(settings, "WECHAT_APP_SECRET", "")
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    hit_429 = False
    for i in range(25):
        resp = await client.post("/api/v1/user/login", json={"code": f"rl_{i}"})
        if resp.status_code == 429:
            hit_429 = True
            assert resp.json()["code"] == 429
            break
    assert hit_429 is True
    limiter.reset()
