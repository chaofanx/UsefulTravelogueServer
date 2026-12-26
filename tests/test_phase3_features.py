"""Phase 3 功能测试：账单多维筛选与搜索、虚拟成员认领、个人跨账本统计。"""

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
async def test_bill_filters_keyword_and_filtered_total(
    client: AsyncClient, db_session: AsyncSession
):
    _, h_owner = await _user(db_session, "p3_flt_owner", "房主")
    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-05", "title": "筛选"},
            headers=h_owner,
        )
    ).json()["data"]
    book_id = book["id"]
    m_owner = book["members"][0]["id"]
    m_friend = (
        await client.post(
            f"/api/v1/books/{book_id}/members",
            json={"nickname": "朋友"},
            headers=h_owner,
        )
    ).json()["data"]["id"]

    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 100, "payer_member_id": m_owner, "remark": "重庆火锅", "date": "2026-05-01"},
        headers=h_owner,
    )
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "餐饮", "amount": 60, "payer_member_id": m_friend, "remark": "奶茶甜品", "date": "2026-05-02"},
        headers=h_owner,
    )
    await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={"category": "交通", "amount": 40, "payer_member_id": m_friend, "remark": "打车火锅店", "date": "2026-05-02"},
        headers=h_owner,
    )

    # 按付款人 + 分类筛选
    r1 = (
        await client.get(
            f"/api/v1/books/{book_id}/bills?payer_member_id={m_friend}&category=餐饮",
            headers=h_owner,
        )
    ).json()["data"]
    assert r1["total"] == 1
    assert r1["total_amount"] == 60.0

    # 按关键词搜索（命中备注里的「火锅」）+ 分页 size=1，total_amount 仍反映全部匹配金额
    r2 = (
        await client.get(
            f"/api/v1/books/{book_id}/bills?keyword=火锅&page=1&size=1",
            headers=h_owner,
        )
    ).json()["data"]
    assert r2["total"] == 2
    assert r2["has_more"] is True
    assert r2["total_amount"] == 140.0


@pytest.mark.asyncio
async def test_virtual_member_claim_preserves_history(
    client: AsyncClient, db_session: AsyncSession
):
    _, h_owner = await _user(db_session, "p3_clm_owner", "组织者")
    guest, h_guest = await _user(db_session, "p3_clm_guest", "真实小明")
    _, h_other = await _user(db_session, "p3_clm_other", "第三人")

    book = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-03", "title": "认领"},
            headers=h_owner,
        )
    ).json()["data"]
    book_id, code = book["id"], book["invite_code"]
    m_owner = book["members"][0]["id"]
    m_placeholder = (
        await client.post(
            f"/api/v1/books/{book_id}/members",
            json={"nickname": "占位小明"},
            headers=h_owner,
        )
    ).json()["data"]["id"]

    # 组织者提前帮占位小明记了一笔 200 元机票（两人均摊）
    bill_resp = await client.post(
        f"/api/v1/books/{book_id}/bills",
        json={
            "category": "交通",
            "amount": 200,
            "payer_member_id": m_owner,
            "split_member_ids": [m_owner, m_placeholder],
            "date": "2026-05-01",
        },
        headers=h_owner,
    )
    assert bill_resp.status_code == 200

    # 非成员凭邀请码预览，应能看到可认领的占位成员
    preview = (
        await client.get(f"/api/v1/books/{book_id}?invite_code={code}", headers=h_guest)
    ).json()["data"]
    assert preview["members"] == []
    assert [m["id"] for m in preview["claimable_members"]] == [m_placeholder]

    # 认领占位成员
    claimed = (
        await client.post(
            f"/api/v1/books/{book_id}/join",
            json={"invite_code": code, "claim_member_id": m_placeholder},
            headers=h_guest,
        )
    ).json()["data"]
    assert claimed["id"] == m_placeholder

    # 认领后直接拥有历史统计与账本访问权
    stats = (await client.get(f"/api/v1/books/{book_id}/statistics", headers=h_guest)).json()["data"]
    assert stats["current_user_stats"]["user_id"] == guest.id
    assert stats["current_user_stats"]["member_id"] == m_placeholder
    assert stats["current_user_stats"]["should_pay"] == 100.0

    # 已被认领的成员不能再被其他人认领
    bad_claim = await client.post(
        f"/api/v1/books/{book_id}/join",
        json={"invite_code": code, "claim_member_id": m_placeholder},
        headers=h_other,
    )
    assert bad_claim.status_code == 400


@pytest.mark.asyncio
async def test_user_cross_book_statistics(client: AsyncClient, db_session: AsyncSession):
    _, h = await _user(db_session, "p3_ust_u", "旅行家", vip=True)

    b1 = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2025-10-01", "end_date": "2025-10-03", "title": "25年出行"},
            headers=h,
        )
    ).json()["data"]
    b2 = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2026-05-01", "end_date": "2026-05-02", "title": "26年出行"},
            headers=h,
        )
    ).json()["data"]
    m2 = b2["members"][0]["id"]
    m2_friend = (
        await client.post(f"/api/v1/books/{b2['id']}/members", json={"nickname": "搭子"}, headers=h)
    ).json()["data"]["id"]

    await client.post(
        f"/api/v1/books/{b1['id']}/bills",
        json={"category": "住宿", "amount": 300, "payer": "旅行家", "date": "2025-10-01"},
        headers=h,
    )
    await client.post(
        f"/api/v1/books/{b2['id']}/bills",
        json={"category": "餐饮", "amount": 200, "payer_member_id": m2, "split_member_ids": [m2, m2_friend], "date": "2026-05-01"},
        headers=h,
    )

    stats = (await client.get("/api/v1/user/statistics", headers=h)).json()["data"]
    assert stats["book_count"] == 2
    assert stats["total_days"] == 5  # 3 + 2
    assert stats["total_paid"] == 500.0
    assert stats["total_should_pay"] == 400.0  # 300 + 100
    assert stats["bill_count"] == 2
    assert {y["year"]: y["total_amount"] for y in stats["yearly_stats"]} == {
        "2025": 300.0,
        "2026": 100.0,
    }
    assert {c["name"]: c["value"] for c in stats["categories"]} == {
        "住宿": 300.0,
        "餐饮": 100.0,
    }
