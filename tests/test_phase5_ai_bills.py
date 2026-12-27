"""Phase 5 测试：AI 智能记账（后台可视化配置、自然语言解析与小票 OCR）。"""

from io import BytesIO

import pytest
from httpx2 import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token
from app.models.user import User
from app.services import ai_bill_service
from app.services.system_service import set_ai_config


async def _user(db: AsyncSession, openid: str, nickname: str, vip: bool = True):
    user = User(openid=openid, nickname=nickname, vip=vip)
    db.add(user)
    await db.flush()
    token = create_access_token(data={"user_id": user.id})
    return user, {"Authorization": f"Bearer {token}"}


async def _enable_ai(db: AsyncSession, *, enabled: bool = True, api_key: str = "test-key"):
    await set_ai_config(
        db,
        enabled=enabled,
        api_base_url="https://api.openai.com/v1",
        api_key=api_key,
        text_model="gpt-4o-mini",
        vision_model="gpt-4o-mini",
        timeout_seconds=30.0,
    )


async def _create_book(client: AsyncClient, headers: dict, title: str = "东京行"):
    resp = await client.post(
        "/api/v1/books",
        json={"start_date": "2026-05-01", "end_date": "2026-05-05", "title": title},
        headers=headers,
    )
    assert resp.status_code == 200
    return resp.json()["data"]


def _make_tiny_png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_ai_parse_requires_vip_and_membership(
    client: AsyncClient, db_session: AsyncSession
):
    await _enable_ai(db_session)
    _, owner_h = await _user(db_session, "p5_owner", "房主", vip=True)
    _, free_h = await _user(db_session, "p5_free", "免费成员", vip=False)
    _, outsider_h = await _user(db_session, "p5_outsider", "路人", vip=True)

    book = await _create_book(client, owner_h)
    bid = book["id"]
    invite_code = book["invite_code"]
    join_resp = await client.post(
        f"/api/v1/books/{bid}/join",
        json={"invite_code": invite_code},
        headers=free_h,
    )
    assert join_resp.status_code == 200

    for h in (free_h, outsider_h):
        r1 = await client.post(
            f"/api/v1/books/{bid}/bills/parse-text",
            json={"text": "拉面50元"},
            headers=h,
        )
        assert r1.status_code == 403
        r2 = await client.post(
            f"/api/v1/books/{bid}/bills/parse-receipt",
            json={"image_url": "/uploads/test.webp"},
            headers=h,
        )
        assert r2.status_code == 403


@pytest.mark.asyncio
async def test_ai_parse_unconfigured_or_disabled_returns_503(
    client: AsyncClient, db_session: AsyncSession
):
    _, h = await _user(db_session, "p5_unconf", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]

    # 默认未配置 → 503
    r1 = await client.post(
        f"/api/v1/books/{bid}/bills/parse-text",
        json={"text": "打车38元"},
        headers=h,
    )
    assert r1.status_code == 503
    r2 = await client.post(
        f"/api/v1/books/{bid}/bills/parse-receipt",
        json={"image_url": "/uploads/missing.webp"},
        headers=h,
    )
    assert r2.status_code == 503

    # 已填写 Key 但开关关闭 → 同样返回 503
    await _enable_ai(db_session, enabled=False, api_key="sk-disabled-key")
    r3 = await client.post(
        f"/api/v1/books/{bid}/bills/parse-text",
        json={"text": "打车38元"},
        headers=h,
    )
    assert r3.status_code == 503


@pytest.mark.asyncio
async def test_ai_parse_locked_book_returns_403(
    client: AsyncClient, db_session: AsyncSession
):
    await _enable_ai(db_session)
    _, h = await _user(db_session, "p5_lock", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]
    lock_resp = await client.post(
        f"/api/v1/books/{bid}/lock", json={"locked": True}, headers=h
    )
    assert lock_resp.status_code == 200

    r1 = await client.post(
        f"/api/v1/books/{bid}/bills/parse-text",
        json={"text": "打车38元"},
        headers=h,
    )
    assert r1.status_code == 403
    r2 = await client.post(
        f"/api/v1/books/{bid}/bills/parse-receipt",
        json={"image_url": "/uploads/test.webp"},
        headers=h,
    )
    assert r2.status_code == 403


@pytest.mark.asyncio
async def test_parse_text_normalizes_draft(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    await _enable_ai(db_session)
    _, h = await _user(db_session, "p5_text", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]
    m_owner = book["members"][0]["id"]
    m_bob = (
        await client.post(
            f"/api/v1/books/{bid}/members", json={"nickname": "小明"}, headers=h
        )
    ).json()["data"]["id"]
    await client.put(
        f"/api/v1/books/{bid}/aliases",
        json={"member_aliases": {"小明": "明明"}},
        headers=h,
    )

    async def _fake_call(ai_cfg: dict, model: str, messages: list[dict]) -> dict:
        assert ai_cfg["api_key"] == "test-key"
        return {
            "amount": 2800.456,
            "currency": "jpy",
            "category": "餐饮",
            "date": "2026-06-01",  # 超出 2026-05-01 ~ 2026-05-05，应被 clamp 到 2026-05-05
            "time": "19:30",
            "payer_member_id": None,
            "payer_name": "明明",
            "split_type": "exact",
            "split_member_ids": None,
            "split_details": {"房主": 1000, "明明": 1800.46},
            "remark": "一兰拉面",
            "confidence": 1.2,
            "raw_summary": "拉面 2800.46 日元",
        }

    monkeypatch.setattr(ai_bill_service, "_call_chat_completion", _fake_call)

    resp = await client.post(
        f"/api/v1/books/{bid}/bills/parse-text",
        json={"text": "一兰拉面2800.46日元，明明付的"},
        headers=h,
    )
    assert resp.status_code == 200
    draft = resp.json()["data"]
    assert draft["amount"] == 2800.46
    assert draft["currency"] == "JPY"
    assert draft["category"] == "餐饮"
    assert draft["date"] == "2026-05-05"
    assert draft["time"] == "19:30"
    assert draft["payer_member_id"] == m_bob
    assert draft["payer_name"] == "明明"
    assert draft["split_type"] == "exact"
    assert draft["split_details"] == {str(m_owner): 1000.0, str(m_bob): 1800.46}
    assert set(draft["split_member_ids"]) == {m_owner, m_bob}
    assert draft["remark"] == "一兰拉面"
    assert draft["confidence"] == 1.0
    assert draft["raw_summary"] == "拉面 2800.46 日元"


@pytest.mark.asyncio
async def test_parse_receipt_ssrf_and_path_traversal_blocked(
    client: AsyncClient, db_session: AsyncSession, monkeypatch, tmp_path
):
    await _enable_ai(db_session)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    _, h = await _user(db_session, "p5_ssrf", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]

    for bad_url in (
        "https://example.com/receipt.jpg",
        "http://169.254.169.254/latest/meta-data/",
        "/uploads/../../.env",
        "/uploads/../secret.webp",
        "/uploads/missing.webp",
    ):
        resp = await client.post(
            f"/api/v1/books/{bid}/bills/parse-receipt",
            json={"image_url": bad_url},
            headers=h,
        )
        assert resp.status_code == 400, f"expected 400 for {bad_url}, got {resp.status_code}"


@pytest.mark.asyncio
async def test_parse_receipt_reads_uploaded_webp_and_returns_draft(
    client: AsyncClient, db_session: AsyncSession, monkeypatch, tmp_path
):
    await _enable_ai(db_session)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    _, h = await _user(db_session, "p5_ocr", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]

    up = await client.post(
        "/api/v1/upload",
        files={"file": ("receipt.png", _make_tiny_png(), "image/png")},
        headers=h,
    )
    assert up.status_code == 200
    rel_url = up.json()["data"]["url"]
    abs_url = f"http://test{rel_url}"

    captured = {}

    async def _fake_call(ai_cfg: dict, model: str, messages: list[dict]) -> dict:
        captured["model"] = model
        captured["messages"] = messages
        return {
            "amount": 128.5,
            "currency": "CNY",
            "category": "购物",
            "date": "2026-05-02",
            "time": "14:15",
            "split_type": "equal",
            "remark": "便利店小票",
            "confidence": 0.92,
            "raw_summary": "便利店消费 ¥128.50",
        }

    monkeypatch.setattr(ai_bill_service, "_call_chat_completion", _fake_call)

    resp = await client.post(
        f"/api/v1/books/{bid}/bills/parse-receipt",
        json={"image_url": abs_url},
        headers=h,
    )
    assert resp.status_code == 200
    draft = resp.json()["data"]
    assert draft["amount"] == 128.5
    assert draft["category"] == "购物"
    assert draft["receipt_image"] == abs_url
    assert draft["confidence"] == 0.92

    user_content = captured["messages"][1]["content"]
    img_url_payload = user_content[1]["image_url"]["url"]
    assert img_url_payload.startswith("data:image/webp;base64,")


@pytest.mark.asyncio
async def test_parse_ai_upstream_failure_returns_502(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    import httpx2 as httpx

    await _enable_ai(db_session)
    _, h = await _user(db_session, "p5_502", "房主", vip=True)
    book = await _create_book(client, h)
    bid = book["id"]

    class _FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("upstream down")

    monkeypatch.setattr(ai_bill_service.httpx, "AsyncClient", _FailingClient)

    resp = await client.post(
        f"/api/v1/books/{bid}/bills/parse-text",
        json={"text": "咖啡30元"},
        headers=h,
    )
    assert resp.status_code == 502
    assert "不可用" in resp.json()["message"]
