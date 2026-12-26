"""账本旅行范围：创建必填、账单/行程日期校验、范围修改、已结束标识。"""

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.book import Book
from app.models.user import User


async def _user(db: AsyncSession, openid: str):
    user = User(openid=openid, nickname=f"范围-{openid}", vip=True)
    db.add(user)
    await db.flush()
    headers = {"Authorization": f"Bearer {create_access_token(data={'user_id': user.id})}"}
    return user, headers


async def _book(client: AsyncClient, headers, start="2026-05-01", end="2026-05-05"):
    resp = await client.post(
        "/api/v1/books",
        json={"title": "范围", "start_date": start, "end_date": end},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


@pytest.mark.asyncio
async def test_create_requires_range(client: AsyncClient, db_session: AsyncSession):
    _, headers = await _user(db_session, "rng_req")
    resp = await client.post("/api/v1/books", json={"title": "缺范围"}, headers=headers)
    assert resp.status_code == 422
    resp = await client.post(
        "/api/v1/books",
        json={"title": "反了", "start_date": "2026-05-05", "end_date": "2026-05-01"},
        headers=headers,
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_bill_and_schedule_dates_must_be_in_range(
    client: AsyncClient, db_session: AsyncSession
):
    user, headers = await _user(db_session, "rng_dates")
    book = await _book(client, headers)
    bid = book["id"]
    assert book["date"] == "2026年5月"

    bill = {"category": "餐饮", "amount": 10, "payer": user.nickname}
    ok = await client.post(f"/api/v1/books/{bid}/bills", json={**bill, "date": "2026-05-03"}, headers=headers)
    assert ok.status_code == 200
    bad = await client.post(f"/api/v1/books/{bid}/bills", json={**bill, "date": "2026-05-06"}, headers=headers)
    assert bad.status_code == 400
    upd = await client.put(
        f"/api/v1/books/{bid}/bills/{ok.json()['data']['id']}",
        json={"date": "2026-04-30"},
        headers=headers,
    )
    assert upd.status_code == 400

    sch = await client.post(f"/api/v1/books/{bid}/schedules", json={"location": "西湖", "date": "2026-05-06"}, headers=headers)
    assert sch.status_code == 400
    sch = await client.post(f"/api/v1/books/{bid}/schedules", json={"location": "西湖", "date": "2026-05-02"}, headers=headers)
    assert sch.status_code == 200


@pytest.mark.asyncio
async def test_shrink_range_rejected_when_records_outside(
    client: AsyncClient, db_session: AsyncSession
):
    user, headers = await _user(db_session, "rng_shrink")
    bid = (await _book(client, headers))["id"]
    await client.post(
        f"/api/v1/books/{bid}/bills",
        json={"category": "餐饮", "amount": 10, "payer": user.nickname, "date": "2026-05-05"},
        headers=headers,
    )
    bad = await client.put(f"/api/v1/books/{bid}", json={"end_date": "2026-05-04"}, headers=headers)
    assert bad.status_code == 400
    good = await client.put(f"/api/v1/books/{bid}", json={"end_date": "2026-05-09"}, headers=headers)
    assert good.status_code == 200
    assert good.json()["data"]["end_date"] == "2026-05-09"


@pytest.mark.asyncio
async def test_legacy_book_must_fill_range_on_edit(
    client: AsyncClient, db_session: AsyncSession
):
    user, headers = await _user(db_session, "rng_legacy")
    book = Book(creator_id=user.id, title="老账本")
    db_session.add(book)
    await db_session.flush()
    from app.models.member import BookMember

    db_session.add(BookMember(book_id=book.id, user_id=user.id, nickname="我", is_creator=True))
    await db_session.flush()

    # 历史账本无范围时不限制日期，也不算已结束
    got = (await client.get(f"/api/v1/books/{book.id}", headers=headers)).json()["data"]
    assert got["ended"] is False and got["start_date"] == ""

    bad = await client.put(f"/api/v1/books/{book.id}", json={"title": "改名"}, headers=headers)
    assert bad.status_code == 400
    ok = await client.put(
        f"/api/v1/books/{book.id}",
        json={"title": "改名", "start_date": "2026-05-01", "end_date": "2026-05-05"},
        headers=headers,
    )
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_ended_flag(client: AsyncClient, db_session: AsyncSession):
    _, headers = await _user(db_session, "rng_ended")
    past = await _book(client, headers, "2020-01-01", "2020-01-05")
    assert past["ended"] is True
    future = (
        await client.post(
            "/api/v1/books",
            json={"title": "未来", "start_date": "2099-01-01", "end_date": "2099-01-05"},
            headers=headers,
        )
    ).json()["data"]
    assert future["ended"] is False
