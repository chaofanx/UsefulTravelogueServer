"""账单以成员 ID 标识付款人/分摊人的测试。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.bill import Bill
from app.models.user import User


async def _user(db: AsyncSession, openid: str) -> tuple[User, dict]:
    user = User(openid=openid, nickname=f"身份-{openid}", vip=True)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


async def _book(client: AsyncClient, headers: dict, extra: list[str]) -> tuple[int, dict[str, int]]:
    """创建账本并添加成员，返回 (book_id, {昵称: member_id})。"""
    book_id = (
        await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "身份"}, headers=headers)
    ).json()["data"]["id"]
    for name in extra:
        await client.post(
            f"/api/v1/books/{book_id}/members", json={"nickname": name}, headers=headers
        )
    members = (await client.get(f"/api/v1/books/{book_id}", headers=headers)).json()["data"]["members"]
    return book_id, {m["nickname"]: m["id"] for m in members}


@pytest.mark.asyncio
async def test_create_bill_by_member_id_fills_names(client: AsyncClient, db_session: AsyncSession):
    _, headers = await _user(db_session, "id_create")
    book_id, ids = await _book(client, headers, ["甲", "乙"])

    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={
            "category": "餐饮",
            "amount": 90,
            "payer_member_id": ids["甲"],
            "split_member_ids": [ids["甲"], ids["乙"]],
        },
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["payer"] == "甲"
    assert data["payer_member_id"] == ids["甲"]
    assert data["split_participants"] == ["甲", "乙"]

    # 分账：乙欠甲 45
    s = (await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)).json()["data"]["settlements"]
    assert len(s) == 1
    assert s[0]["from_user"]["nickname"] == "乙"
    assert s[0]["to_user"]["nickname"] == "甲"
    assert s[0]["amount"] == 45.0


@pytest.mark.asyncio
async def test_legacy_name_only_request_still_works(client: AsyncClient, db_session: AsyncSession):
    """旧客户端只传昵称：后端反查并补全成员 ID。"""
    _, headers = await _user(db_session, "id_legacy")
    book_id, ids = await _book(client, headers, ["甲"])

    data = (
        await client.post(
            f"/api/v1/books/{book_id}/bills",
            json={"category": "餐饮", "amount": 10, "payer": "甲", "split_participants": ["甲"]},
            headers=headers,
        )
    ).json()["data"]
    assert data["payer_member_id"] == ids["甲"]
    assert data["split_member_ids"] == [ids["甲"]]


@pytest.mark.asyncio
async def test_invalid_member_ids_rejected(client: AsyncClient, db_session: AsyncSession):
    _, headers = await _user(db_session, "id_invalid")
    book_id, ids = await _book(client, headers, ["甲"])
    _, other_headers = await _user(db_session, "id_invalid_other")
    _, other_ids = await _book(client, other_headers, ["外人"])
    url = f"/api/v1/books/{book_id}/bills"

    # 付款人是别的账本的成员
    resp = await client.post(
        url,
        json={"category": "餐饮", "amount": 1, "payer_member_id": other_ids["外人"]},
        headers=headers,
    )
    assert resp.status_code == 400
    # 分摊人是别的账本的成员
    resp = await client.post(
        url,
        json={
            "category": "餐饮",
            "amount": 1,
            "payer_member_id": ids["甲"],
            "split_member_ids": [other_ids["外人"]],
        },
        headers=headers,
    )
    assert resp.status_code == 400
    # 两个付款人字段都没传
    resp = await client.post(url, json={"category": "餐饮", "amount": 1}, headers=headers)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_duplicate_nicknames_are_distinguished_by_id(
    client: AsyncClient, db_session: AsyncSession
):
    """两个成员昵称相同（一个是登录用户昵称，另一个手动添加）时，按 ID 仍能正确分账。"""
    user, headers = await _user(db_session, "id_dup")
    book_id, ids = await _book(client, headers, [])
    creator_id = ids[user.nickname]
    # 手动添加与创建者同昵称的成员：add_member 会拒绝同名，改为直接写库模拟历史重名数据
    from app.models.member import BookMember

    dup = BookMember(book_id=book_id, nickname=user.nickname, avatar_color="#000000")
    db_session.add(dup)
    await db_session.flush()

    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={
            "category": "餐饮",
            "amount": 100,
            "payer_member_id": creator_id,
            "split_member_ids": [creator_id, dup.id],
        },
        headers=headers,
    )
    assert resp.status_code == 200
    s = (await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)).json()["data"]["settlements"]
    assert len(s) == 1
    assert s[0]["from_user"]["member_id"] == dup.id
    assert s[0]["to_user"]["member_id"] == creator_id
    assert s[0]["amount"] == 50.0


@pytest.mark.asyncio
async def test_remove_member_cleans_bill_references(client: AsyncClient, db_session: AsyncSession):
    """有历史账单的成员被软删除，保留历史账务与分账；无历史记录的成员物理删除。"""
    from app.models.member import BookMember

    _, headers = await _user(db_session, "id_remove")
    book_id, ids = await _book(client, headers, ["甲", "乙", "丙"])
    bill_id = (
        await client.post(
            f"/api/v1/books/{book_id}/bills",
            json={
                "category": "餐饮",
                "amount": 60,
                "payer_member_id": ids["甲"],
                "split_member_ids": [ids["甲"], ids["乙"]],
            },
            headers=headers,
        )
    ).json()["data"]["id"]

    # 无历史的丙 → 物理删除
    assert (await client.delete(f"/api/v1/books/{book_id}/members/{ids['丙']}", headers=headers)).status_code == 200
    assert (await db_session.execute(select(BookMember).where(BookMember.id == ids["丙"]))).scalar_one_or_none() is None

    # 有历史的乙、甲 → 软删除，账单与分账完整保留
    assert (await client.delete(f"/api/v1/books/{book_id}/members/{ids['乙']}", headers=headers)).status_code == 200
    assert (await client.delete(f"/api/v1/books/{book_id}/members/{ids['甲']}", headers=headers)).status_code == 200

    bill = (await db_session.execute(select(Bill).where(Bill.id == bill_id))).scalar_one()
    await db_session.refresh(bill)
    assert bill.split_member_ids == [ids["甲"], ids["乙"]]
    assert bill.payer_member_id == ids["甲"]

    m_a = (await db_session.execute(select(BookMember).where(BookMember.id == ids["甲"]))).scalar_one()
    assert m_a.is_active is False and m_a.left_at is not None

    groups = (await client.get(f"/api/v1/books/{book_id}/bills", headers=headers)).json()["data"]["groups"]
    assert groups[0]["bills"][0]["payer"] == "甲"
    assert groups[0]["bills"][0]["payer_member_id"] == ids["甲"]

    # 分账仍正确反映乙欠甲 30
    s = (await client.get(f"/api/v1/books/{book_id}/settlements", headers=headers)).json()["data"]["settlements"]
    assert len(s) == 1
    assert s[0]["from_user"]["member_id"] == ids["乙"]
    assert s[0]["to_user"]["member_id"] == ids["甲"]
    assert s[0]["amount"] == 30.0

    # 活跃成员列表不包含已软删除成员
    book = (await client.get(f"/api/v1/books/{book_id}", headers=headers)).json()["data"]
    assert [m["nickname"] for m in book["members"]] == [m["nickname"] for m in book["members"] if m["nickname"] not in ("甲", "乙")]
