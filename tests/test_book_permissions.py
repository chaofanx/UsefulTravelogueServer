"""账本级鉴权测试：非成员不可访问，成员可访问，仅创建者可解散/改别名。"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.user import User


async def _user(db: AsyncSession, openid: str) -> tuple[User, dict]:
    user = User(openid=openid, nickname=f"用户-{openid}", vip=True)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


async def _book_with_bill(client: AsyncClient, headers: dict) -> tuple[int, int, int]:
    """创建账本、一笔账单、一条行程，返回 (book_id, bill_id, schedule_id)。"""
    resp = await client.post("/api/v1/books", json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": "权限测试"}, headers=headers)
    book_id = resp.json()["data"]["id"]
    resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 10, "payer": "x"},
        headers=headers,
    )
    bill_id = resp.json()["data"]["id"]
    resp = await client.post(
        f"/api/v1/books/{book_id}/schedules",
        json={"location": "西湖", "date": "2026-05-01"},
        headers=headers,
    )
    schedule_id = resp.json()["data"]["id"]
    return book_id, bill_id, schedule_id


@pytest.mark.asyncio
async def test_non_member_cannot_access_book_resources(
    client: AsyncClient, db_session: AsyncSession
):
    _, owner = await _user(db_session, "perm_owner")
    _, stranger = await _user(db_session, "perm_stranger")
    book_id, bill_id, schedule_id = await _book_with_bill(client, owner)
    base = f"/api/v1/books/{book_id}"

    checks = [
        ("get", f"{base}/bills", None),
        ("post", f"{base}/bills", {"category": "餐饮", "amount": 1, "payer": "x"}),
        ("put", f"{base}/bills/{bill_id}", {"amount": 99}),
        ("delete", f"{base}/bills/{bill_id}", None),
        ("get", f"{base}/schedules", None),
        ("put", f"{base}/schedules/{schedule_id}", {"location": "x"}),
        ("delete", f"{base}/schedules/{schedule_id}", None),
        ("get", f"{base}/statistics", None),
        ("get", f"{base}/settlements", None),
        ("get", f"{base}/settlements/team", None),
        ("get", f"{base}/export", None),
        ("put", base, {"title": "hack"}),
        ("put", f"{base}/aliases", {"member_aliases": {}}),
        ("delete", base, None),
        ("post", f"{base}/members", {"nickname": "闯入者"}),
    ]
    for method, url, body in checks:
        resp = await client.request(method, url, json=body, headers=stranger)
        assert resp.status_code == 403, (method, url, resp.status_code)
        assert resp.json()["code"] == 403

    # 数据未被改动
    resp = await client.get(f"{base}/bills", headers=owner)
    assert resp.json()["data"]["groups"][0]["bills"][0]["amount"] == 10


@pytest.mark.asyncio
async def test_non_member_book_detail_hides_members(
    client: AsyncClient, db_session: AsyncSession
):
    """邀请落地页：非成员可见账本基本信息，但看不到成员名单。"""
    _, owner = await _user(db_session, "detail_owner")
    _, stranger = await _user(db_session, "detail_stranger")
    book_id, _, _ = await _book_with_bill(client, owner)

    resp = await client.get(f"/api/v1/books/{book_id}", headers=stranger)
    data = resp.json()["data"]
    assert data["title"] == "权限测试"
    assert data["members"] == []

    resp = await client.get(f"/api/v1/books/{book_id}", headers=owner)
    assert len(resp.json()["data"]["members"]) == 1


@pytest.mark.asyncio
async def test_member_can_access_but_only_creator_can_dissolve(
    client: AsyncClient, db_session: AsyncSession
):
    _, owner = await _user(db_session, "mem_owner")
    _, guest = await _user(db_session, "mem_guest")
    book_id, bill_id, _ = await _book_with_bill(client, owner)
    base = f"/api/v1/books/{book_id}"

    # 被邀请者加入后成为成员
    assert (await client.post(f"{base}/join", headers=guest)).status_code == 200
    assert (await client.get(f"{base}/bills", headers=guest)).status_code == 200
    resp = await client.put(f"{base}/bills/{bill_id}", json={"amount": 20}, headers=guest)
    assert resp.status_code == 200

    # 成员不能解散账本、改别名
    assert (await client.delete(base, headers=guest)).status_code == 403
    resp = await client.put(f"{base}/aliases", json={"member_aliases": {}}, headers=guest)
    assert resp.status_code == 403

    # 创建者可以
    assert (await client.delete(base, headers=owner)).status_code == 200
    assert (await client.get(f"{base}/bills", headers=owner)).status_code == 404


@pytest.mark.asyncio
async def test_cannot_touch_bill_of_another_book(
    client: AsyncClient, db_session: AsyncSession
):
    """成员 A 不能通过自己账本的路径修改/删除别的账本的账单（IDOR）。"""
    _, owner_a = await _user(db_session, "idor_a")
    _, owner_b = await _user(db_session, "idor_b")
    book_a, bill_a, sched_a = await _book_with_bill(client, owner_a)
    book_b, _, _ = await _book_with_bill(client, owner_b)

    resp = await client.put(
        f"/api/v1/books/{book_b}/bills/{bill_a}", json={"amount": 1}, headers=owner_b
    )
    assert resp.status_code == 404
    resp = await client.delete(f"/api/v1/books/{book_b}/bills/{bill_a}", headers=owner_b)
    assert resp.status_code == 404
    resp = await client.delete(
        f"/api/v1/books/{book_b}/schedules/{sched_a}", headers=owner_b
    )
    assert resp.status_code == 404

    resp = await client.get(f"/api/v1/books/{book_a}/bills", headers=owner_a)
    assert resp.json()["data"]["groups"][0]["bills"][0]["amount"] == 10


@pytest.mark.asyncio
async def test_system_categories(client: AsyncClient):
    resp = await client.get("/api/v1/system/categories")
    cats = resp.json()["data"]["categories"]
    assert [c["name"] for c in cats][0] == "餐饮"
    assert {"name": "其他", "icon": "📦"} in cats
