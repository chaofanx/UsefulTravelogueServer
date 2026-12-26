"""结算记录（已还款标记）测试。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.user import User


async def _user(db: AsyncSession, openid: str) -> tuple[User, dict]:
    user = User(openid=openid, nickname=f"结算-{openid}", vip=True)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


async def _setup(client: AsyncClient, db: AsyncSession, openid: str):
    """创建账本 + 同伴；创建者付 100 元，全员均分 → 同伴欠创建者 50。"""
    user, headers = await _user(db, openid)
    book_id = (
        await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "结算"}, headers=headers)
    ).json()["data"]["id"]
    await client.post(
        f"/api/v1/books/{book_id}/members", json={"nickname": "同伴"}, headers=headers
    )
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 100, "payer": user.nickname},
        headers=headers,
    )
    s = (
        await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)
    ).json()["data"]["settlements"][0]
    return book_id, headers, s["from_user"]["member_id"], s["to_user"]["member_id"]


@pytest.mark.asyncio
async def test_partial_record_reduces_settlement(client: AsyncClient, db_session: AsyncSession):
    book_id, headers, from_id, to_id = await _setup(client, db_session, "rec_partial")
    base = f"/api/v1/books/{book_id}/settlements"

    resp = await client.post(
        f"{base}/records",
        json={"from_member_id": from_id, "to_member_id": to_id, "amount": 20},
        headers=headers,
    )
    assert resp.status_code == 200

    for mode in ("smart", "traditional"):
        data = (await client.get(f"{base}?mode={mode}", headers=headers)).json()["data"]
        assert len(data["settlements"]) == 1
        assert data["settlements"][0]["amount"] == 30.0


@pytest.mark.asyncio
async def test_full_record_clears_and_delete_restores(
    client: AsyncClient, db_session: AsyncSession
):
    book_id, headers, from_id, to_id = await _setup(client, db_session, "rec_full")
    base = f"/api/v1/books/{book_id}/settlements"

    resp = await client.post(
        f"{base}/records",
        json={"from_member_id": from_id, "to_member_id": to_id, "amount": 50},
        headers=headers,
    )
    record_id = resp.json()["data"]["id"]
    for mode in ("smart", "traditional"):
        data = (await client.get(f"{base}?mode={mode}", headers=headers)).json()["data"]
        assert data["settlements"] == []

    listed = (await client.get(f"{base}/records", headers=headers)).json()["data"]["records"]
    assert [r["id"] for r in listed] == [record_id]

    assert (await client.delete(f"{base}/records/{record_id}", headers=headers)).status_code == 200
    data = (await client.get(base, headers=headers)).json()["data"]
    assert data["settlements"][0]["amount"] == 50.0


@pytest.mark.asyncio
async def test_record_validation(client: AsyncClient, db_session: AsyncSession):
    book_id, headers, from_id, to_id = await _setup(client, db_session, "rec_valid")
    url = f"/api/v1/books/{book_id}/settlements/records"

    same = await client.post(
        url, json={"from_member_id": from_id, "to_member_id": from_id, "amount": 1}, headers=headers
    )
    assert same.status_code == 400
    foreign = await client.post(
        url, json={"from_member_id": from_id, "to_member_id": 999999, "amount": 1}, headers=headers
    )
    assert foreign.status_code == 400
    zero = await client.post(
        url, json={"from_member_id": from_id, "to_member_id": to_id, "amount": 0}, headers=headers
    )
    assert zero.status_code == 422


@pytest.mark.asyncio
async def test_non_member_and_cross_book_record(client: AsyncClient, db_session: AsyncSession):
    book_id, headers, from_id, to_id = await _setup(client, db_session, "rec_perm")
    _, stranger = await _user(db_session, "rec_stranger")
    url = f"/api/v1/books/{book_id}/settlements/records"

    assert (await client.get(url, headers=stranger)).status_code == 403
    assert (
        await client.post(
            url,
            json={"from_member_id": from_id, "to_member_id": to_id, "amount": 1},
            headers=stranger,
        )
    ).status_code == 403

    # 另一账本的成员不能删除本账本的记录
    rec_id = (
        await client.post(
            url,
            json={"from_member_id": from_id, "to_member_id": to_id, "amount": 1},
            headers=headers,
        )
    ).json()["data"]["id"]
    other_book = (
        await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "别的"}, headers=stranger)
    ).json()["data"]["id"]
    resp = await client.delete(
        f"/api/v1/books/{other_book}/settlements/records/{rec_id}", headers=stranger
    )
    assert resp.status_code == 404
