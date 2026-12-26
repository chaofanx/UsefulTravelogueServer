"""多币种账单与汇率服务测试。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.security import create_access_token
from app.models.user import User
from app.services import exchange_rate_service as svc


async def _setup(client: AsyncClient, db: AsyncSession, openid: str):
    user = User(openid=openid, nickname=f"币种-{openid}", vip=True)
    db.add(user)
    await db.flush()
    headers = {"Authorization": f"Bearer {create_access_token(data={'user_id': user.id})}"}
    book_id = (
        await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "币种"}, headers=headers)
    ).json()["data"]["id"]
    return user, headers, book_id


def _bill(book_id: int) -> str:
    return f"/api/v1/books/{book_id}/bills"


@pytest.mark.asyncio
async def test_foreign_bill_is_converted_and_snapshotted(
    client: AsyncClient, db_session: AsyncSession
):
    user, headers, book_id = await _setup(client, db_session, "cur_create")
    resp = await client.post(
        _bill(book_id),
        json={"category": "餐饮", "amount": 5000, "currency": "jpy", "payer": user.nickname},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["currency"] == "JPY"
    assert data["original_amount"] == 5000
    assert data["amount"] == 250.0  # 5000 × 0.05
    assert data["exchange_rate"] == pytest.approx(0.05)

    listed = (await client.get(_bill(book_id), headers=headers)).json()["data"]
    assert listed["total_amount"] == 250.0  # 统计按人民币汇总


@pytest.mark.asyncio
async def test_cny_bill_unchanged(client: AsyncClient, db_session: AsyncSession):
    user, headers, book_id = await _setup(client, db_session, "cur_cny")
    data = (
        await client.post(
            _bill(book_id),
            json={"category": "餐饮", "amount": 12.5, "payer": user.nickname},
            headers=headers,
        )
    ).json()["data"]
    assert data["currency"] == "CNY"
    assert data["amount"] == 12.5
    assert data["original_amount"] is None
    assert data["exchange_rate"] is None


@pytest.mark.asyncio
async def test_settlement_uses_cny_amount(client: AsyncClient, db_session: AsyncSession):
    user, headers, book_id = await _setup(client, db_session, "cur_settle")
    await client.post(
        f"/api/v1/books/{book_id}/members", json={"nickname": "同伴"}, headers=headers
    )
    await client.post(
        _bill(book_id),
        json={"category": "餐饮", "amount": 4000, "currency": "JPY", "payer": user.nickname},
        headers=headers,
    )  # 200 元，两人均摊
    s = (await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)).json()[
        "data"
    ]["settlements"]
    assert len(s) == 1 and s[0]["amount"] == 100.0


@pytest.mark.asyncio
async def test_unsupported_currency_and_rate_unavailable(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    user, headers, book_id = await _setup(client, db_session, "cur_bad")
    body = {"category": "餐饮", "amount": 1, "payer": user.nickname}

    resp = await client.post(_bill(book_id), json={**body, "currency": "XYZ"}, headers=headers)
    assert resp.status_code == 400

    async def _boom() -> dict:
        raise RuntimeError("network down")

    monkeypatch.setattr(svc, "_fetch_rates", _boom)
    resp = await client.post(_bill(book_id), json={**body, "currency": "JPY"}, headers=headers)
    assert resp.status_code == 400
    assert "汇率" in resp.json()["message"]
    # 人民币账单不依赖汇率服务
    resp = await client.post(_bill(book_id), json=body, headers=headers)
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_update_keeps_rate_snapshot_and_requires_amount_on_switch(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    user, headers, book_id = await _setup(client, db_session, "cur_update")
    bill = (
        await client.post(
            _bill(book_id),
            json={"category": "餐饮", "amount": 5000, "currency": "JPY", "payer": user.nickname},
            headers=headers,
        )
    ).json()["data"]
    url = f"{_bill(book_id)}/{bill['id']}"

    # 汇率变化后，只改备注不影响折算
    async def _new_rates() -> dict:
        return {"rates": {"CNY": 1, "JPY": 10.0}, "updated_at": "later"}

    monkeypatch.setattr(svc, "_fetch_rates", _new_rates)
    monkeypatch.setattr(svc, "_cache", {"rates": None, "updated_at": "", "fetched_at": 0.0})
    data = (await client.put(url, json={"remark": "改备注"}, headers=headers)).json()["data"]
    assert data["amount"] == 250.0

    # 改金额沿用记账时的汇率（0.05），不是新汇率（0.1）
    data = (await client.put(url, json={"amount": 6000}, headers=headers)).json()["data"]
    assert data["original_amount"] == 6000
    assert data["amount"] == 300.0

    # 更换币种必须同时传金额
    assert (await client.put(url, json={"currency": "USD"}, headers=headers)).status_code == 400
    # 换回人民币：清掉原币种信息
    data = (
        await client.put(url, json={"currency": "CNY", "amount": 88}, headers=headers)
    ).json()["data"]
    assert data["currency"] == "CNY"
    assert data["amount"] == 88
    assert data["original_amount"] is None and data["exchange_rate"] is None


@pytest.mark.asyncio
async def test_exchange_rates_endpoint_and_cache(
    client: AsyncClient, _stub_exchange_rates, monkeypatch
):
    resp = await client.get("/api/v1/system/exchange-rates")
    assert resp.status_code == 200
    data = resp.json()["data"]
    by_code = {c["code"]: c for c in data["currencies"]}
    assert data["base"] == "CNY"
    assert by_code["CNY"]["rate"] == 1.0
    assert by_code["USD"]["rate"] == pytest.approx(8.0)
    assert by_code["VND"]["rate"] == pytest.approx(0.00025)
    assert "EUR" not in by_code  # 桩数据里没有的币种不返回

    await client.get("/api/v1/system/exchange-rates")
    assert _stub_exchange_rates["n"] == 1  # 命中缓存，没有再请求

    # 缓存过期后刷新失败：沿用过期缓存而不是报错
    svc._cache["fetched_at"] -= svc.CACHE_TTL_SECONDS + 1

    async def _boom() -> dict:
        raise RuntimeError("down")

    monkeypatch.setattr(svc, "_fetch_rates", _boom)
    resp = await client.get("/api/v1/system/exchange-rates")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_validate_currency():
    assert svc.validate_currency("usd") == "USD"
    with pytest.raises(BadRequestError):
        svc.validate_currency("ABC")
