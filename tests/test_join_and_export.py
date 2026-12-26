"""join_book 昵称重名提示与 Excel 导出币种列测试。"""

from io import BytesIO

import pytest
from httpx2 import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.user import User


async def _user(db: AsyncSession, openid: str, nickname: str, vip: bool = False):
    user = User(openid=openid, nickname=nickname, vip=vip)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


async def _create_book(client: AsyncClient, headers: dict, title: str) -> tuple[int, str]:
    data = (
        await client.post(
            "/api/v1/books",
            json={"start_date": "2000-01-01", "end_date": "2099-12-31", "title": title},
            headers=headers,
        )
    ).json()["data"]
    return data["id"], data["invite_code"]


@pytest.mark.asyncio
async def test_join_book_duplicate_nickname_returns_409_with_suggestion(
    client: AsyncClient, db_session: AsyncSession
):
    _, owner = await _user(db_session, "join_owner", "小明")
    book_id, invite_code = await _create_book(client, owner, "重名")
    _, guest = await _user(db_session, "join_2", "小明")
    url = f"/api/v1/books/{book_id}/join"

    resp = await client.post(url, json={"invite_code": invite_code}, headers=guest)
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == 409
    assert "小明" in body["message"]
    assert body["data"]["suggested_nickname"] == "小明(2)"

    # 冲突时不能留下半条成员记录
    members = (await client.get(f"/api/v1/books/{book_id}", headers=owner)).json()["data"]["members"]
    assert [m["nickname"] for m in members] == ["小明"]

    # 带改过的昵称重试成功；只改本账本内昵称，不动用户资料
    resp = await client.post(
        url, json={"invite_code": invite_code, "nickname": "小明B"}, headers=guest
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["nickname"] == "小明B"
    profile = (await client.get("/api/v1/user/profile", headers=guest)).json()["data"]
    assert profile["nickname"] == "小明"


@pytest.mark.asyncio
async def test_join_book_retry_with_taken_nickname_still_409(
    client: AsyncClient, db_session: AsyncSession
):
    _, owner = await _user(db_session, "join_retry_owner", "小明")
    book_id, invite_code = await _create_book(client, owner, "重试")
    _, guest = await _user(db_session, "join_retry_guest", "小明")
    url = f"/api/v1/books/{book_id}/join"

    resp = await client.post(
        url, json={"invite_code": invite_code, "nickname": " 小明 "}, headers=guest
    )
    assert resp.status_code == 409
    # 纯空白昵称不能加入
    resp = await client.post(
        url, json={"invite_code": invite_code, "nickname": "   "}, headers=guest
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_join_book_long_nickname_suggestion_stays_within_column(
    client: AsyncClient, db_session: AsyncSession
):
    long_name = "长" * 32
    _, owner = await _user(db_session, "join_long_owner", long_name)
    book_id, invite_code = await _create_book(client, owner, "长名")
    _, guest = await _user(db_session, "join_long_guest", long_name)

    resp = await client.post(
        f"/api/v1/books/{book_id}/join",
        json={"invite_code": invite_code},
        headers=guest,
    )
    assert resp.status_code == 409
    suggested = resp.json()["data"]["suggested_nickname"]
    assert suggested == "长" * 29 + "(2)"
    assert len(suggested) == 32


@pytest.mark.asyncio
async def test_join_book_unique_nickname_unchanged(client: AsyncClient, db_session: AsyncSession):
    _, owner = await _user(db_session, "join_ok_owner", "小明")
    book_id, invite_code = await _create_book(client, owner, "正常")
    _, guest = await _user(db_session, "join_ok_guest", "小红")
    resp = await client.post(
        f"/api/v1/books/{book_id}/join",
        json={"invite_code": invite_code},
        headers=guest,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["nickname"] == "小红"


@pytest.mark.asyncio
async def test_export_includes_currency_columns(client: AsyncClient, db_session: AsyncSession):
    user, headers = await _user(db_session, "export_cur", "导出", vip=True)
    book_id, _ = await _create_book(client, headers, "导出")
    bills_url = f"/api/v1/books/{book_id}/bills"
    await client.post(
        bills_url,
        json={"category": "餐饮", "amount": 5000, "currency": "JPY", "payer": user.nickname},
        headers=headers,
    )
    await client.post(
        bills_url,
        json={"category": "交通", "amount": 30, "payer": user.nickname},
        headers=headers,
    )

    resp = await client.get(f"/api/v1/books/{book_id}/export", headers=headers)
    assert resp.status_code == 200
    ws = load_workbook(BytesIO(resp.content))["账单明细"]
    header = [c.value for c in ws[1]]
    assert header[:6] == ["日期", "类型", "金额(人民币)", "币种", "原币种金额", "汇率"]

    rows = {r[1].value: [c.value for c in r] for r in ws.iter_rows(min_row=2)}
    jpy = rows["餐饮"]
    assert (jpy[2], jpy[3], jpy[4]) == (250, "JPY", 5000)
    assert jpy[5] == pytest.approx(0.05)
    cny = rows["交通"]
    assert (cny[2], cny[3], cny[4], cny[5]) == (30, "CNY", None, None)
    assert jpy[6] == user.nickname
