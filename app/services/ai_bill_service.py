"""AI 智能记账服务 — 基于 OpenAI 兼容 Chat Completions 接口实现自然语言与小票解析。"""

import asyncio
import base64
import json
import logging
import math
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx2 as httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.models.book import Book
from app.models.member import BookMember
from app.services.book_service import ensure_book_unlocked
from app.services.settlement_service import SPLIT_TYPES
from app.services.system_service import get_ai_config
from app.utils.constants import CATEGORY_ICON_MAP, CURRENCY_MAP, today_str

logger = logging.getLogger(__name__)

_SAFE_UPLOAD_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(?:webp|jpg|jpeg|png|gif)$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*([\s\S]*?)\s*```$", re.IGNORECASE)

_MIME_BY_SUFFIX = {
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
}


def _ensure_ai_configured(ai_cfg: dict) -> None:
    if not ai_cfg.get("enabled") or not str(ai_cfg.get("api_key") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": 503, "message": "AI 智能记账服务暂未启用或未配置，请联系管理员在后台开启"},
        )


async def _load_book_context(
    db: AsyncSession, book_id: int
) -> tuple[Book, list[BookMember], list[str]]:
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")
    await ensure_book_unlocked(db, book_id)

    members = list(
        (
            await db.execute(
                select(BookMember)
                .where(BookMember.book_id == book_id, BookMember.is_active.is_(True))
                .order_by(BookMember.id)
            )
        )
        .scalars()
        .all()
    )

    valid_categories = list(CATEGORY_ICON_MAP.keys())
    seen = set(valid_categories)
    for item in book.custom_categories or []:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            if name and name not in seen:
                valid_categories.append(name)
                seen.add(name)

    return book, members, valid_categories


async def _resolve_local_upload_image(image_url: str) -> tuple[bytes, str]:
    """仅从本地 UPLOAD_DIR 读取已上传图片，严格防止 SSRF 与路径穿越。"""
    parsed_path = urlparse(image_url.strip()).path
    if not parsed_path.startswith("/uploads/"):
        raise BadRequestError("无效的小票图片路径，请先上传图片")

    filename = parsed_path[len("/uploads/") :]
    if not _SAFE_UPLOAD_FILENAME_RE.match(filename):
        raise BadRequestError("无效的小票图片路径，请先上传图片")

    upload_root = settings.upload_path.resolve()
    target = (upload_root / filename).resolve()
    if target.parent != upload_root or not target.is_file():
        raise BadRequestError("无效的小票图片路径，请先上传图片")

    mime = _MIME_BY_SUFFIX.get(target.suffix.lower())
    if not mime:
        raise BadRequestError("不支持的小票图片格式")

    content = await asyncio.to_thread(target.read_bytes)
    if not content:
        raise BadRequestError("小票图片内容为空")
    return content, mime


def _build_system_prompt(
    book: Book, members: list[BookMember], valid_categories: list[str]
) -> str:
    aliases = book.member_aliases or {}
    member_entries = [
        {"id": m.id, "name": m.nickname, "alias": aliases.get(m.nickname, "")}
        for m in members
    ]
    categories_str = ", ".join(valid_categories)
    currencies_str = ", ".join(CURRENCY_MAP.keys())
    base_currency = book.base_currency or "CNY"
    date_range = f"{book.start_date} ~ {book.end_date}" if book.start_date and book.end_date else "不限"

    return (
        "你是旅行多人记账助手。请从用户输入或小票图片中提取一笔消费的结构化 JSON，不要输出任何额外文字或解释。\n"
        f"- 今天日期：{today_str()}\n"
        f"- 账本行程日期范围：{date_range}\n"
        f"- 账本基准币种：{base_currency}\n"
        f"- 允许的分类：{categories_str}（无法归类时填「其他」）\n"
        f"- 允许的币种代码：{currencies_str}\n"
        f"- 账本成员：{json.dumps(member_entries, ensure_ascii=False)}\n"
        "请严格返回包含以下键的 JSON 对象：\n"
        "{\n"
        '  "amount": number | null,\n'
        '  "currency": string,\n'
        '  "category": string,\n'
        '  "date": "YYYY-MM-DD" | null,\n'
        '  "time": "HH:MM" | null,\n'
        '  "payer_member_id": int | null,\n'
        '  "payer_name": string | null,\n'
        '  "split_type": "equal" | "exact" | "shares" | "percentage" | "pool",\n'
        '  "split_member_ids": int[] | null,\n'
        '  "split_member_names": string[] | null,\n'
        '  "split_details": object | null,\n'
        '  "remark": string,\n'
        '  "confidence": number | null,\n'
        '  "raw_summary": string\n'
        "}\n"
        "规则：金额取总实付金额（正数）；如果提到公费/公款/公共钱包支付则 split_type 填 \"pool\"；"
        "不确定字段填 null 或空字符串；confidence 取 0~1；raw_summary 用简洁中文概括识别结果。"
    )


def _extract_json_object(content: str) -> dict:
    text = content.strip()
    fence_match = _CODE_FENCE_RE.match(text)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("模型未返回 JSON 对象")
        parsed = json.loads(text[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("模型返回结果不是 JSON 对象")
    return parsed


async def _call_chat_completion(ai_cfg: dict, model: str, messages: list[dict]) -> dict:
    base_url = str(ai_cfg["api_base_url"]).rstrip("/")
    api_key = str(ai_cfg["api_key"]).strip()
    timeout = float(ai_cfg.get("timeout_seconds") or 30.0)
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        raw_content = data["choices"][0]["message"]["content"]
        if isinstance(raw_content, list):
            raw_content = "".join(
                part.get("text", "")
                for part in raw_content
                if isinstance(part, dict)
            )
        if not isinstance(raw_content, str) or not raw_content.strip():
            raise ValueError("模型返回内容为空")
        return _extract_json_object(raw_content)
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
        logger.warning("AI bill parsing failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": 502, "message": "AI 识别服务暂时不可用，请稍后重试或手动记账"},
        ) from exc


async def test_ai_connection(ai_cfg: dict) -> tuple[bool, str]:
    """测试后台配置的 AI 接口连通性，返回 (是否成功, 提示信息)。"""
    api_key = str(ai_cfg.get("api_key") or "").strip()
    if not api_key:
        return False, "请先填写 API Key"

    base_url = str(ai_cfg.get("api_base_url") or "").rstrip("/")
    model = str(ai_cfg.get("text_model") or "").strip()
    timeout = min(float(ai_cfg.get("timeout_seconds") or 15.0), 15.0)
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 8,
        "temperature": 0,
    }
    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        if not data.get("choices"):
            return False, "接口返回缺少 choices 字段"
        return True, f"连接成功！模型 {model} 响应正常"
    except httpx.HTTPStatusError as exc:
        return False, f"连接失败：HTTP {exc.response.status_code}"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        return False, f"连接失败：{exc}"


def _resolve_member_id(value: object, active_ids: set[int], name_to_id: dict[str, int]) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value in active_ids:
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if s.isdigit():
            mid = int(s)
            if mid in active_ids:
                return mid
        return name_to_id.get(s.lower())
    return None


def _normalize_date(value: object, book: Book) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return None
    if book.start_date and s < book.start_date:
        return book.start_date
    if book.end_date and s > book.end_date:
        return book.end_date
    return s


def _normalize_draft(
    raw: dict,
    book: Book,
    members: list[BookMember],
    valid_categories: list[str],
    receipt_image: str | None = None,
) -> dict:
    aliases = book.member_aliases or {}
    active_ids = {m.id for m in members}
    name_to_id: dict[str, int] = {}
    for m in members:
        if m.nickname:
            name_to_id[m.nickname.strip().lower()] = m.id
        alias = aliases.get(m.nickname)
        if isinstance(alias, str) and alias.strip():
            name_to_id[alias.strip().lower()] = m.id

    # 金额
    amount: float | None = None
    raw_amount = raw.get("amount")
    if raw_amount is not None and not isinstance(raw_amount, bool):
        try:
            parsed_amt = float(raw_amount)
            if math.isfinite(parsed_amt) and parsed_amt > 0:
                amount = round(parsed_amt, 2)
        except (TypeError, ValueError):
            amount = None

    # 币种
    base_currency = (book.base_currency or "CNY").upper()
    raw_currency = str(raw.get("currency") or "").strip().upper()
    currency = raw_currency if raw_currency in CURRENCY_MAP else base_currency

    # 分类
    raw_category = str(raw.get("category") or "").strip()
    category = raw_category if raw_category in valid_categories else "其他"

    # 日期与时间
    bill_date = _normalize_date(raw.get("date"), book)
    raw_time = raw.get("time")
    bill_time = (
        raw_time.strip()
        if isinstance(raw_time, str) and _TIME_RE.match(raw_time.strip())
        else None
    )

    # 付款人
    raw_payer_name = raw.get("payer_name")
    payer_name = raw_payer_name.strip()[:32] if isinstance(raw_payer_name, str) and raw_payer_name.strip() else None
    payer_member_id = _resolve_member_id(raw.get("payer_member_id"), active_ids, name_to_id)
    if payer_member_id is None and payer_name:
        payer_member_id = name_to_id.get(payer_name.lower())

    # 分摊方式
    raw_split_type = str(raw.get("split_type") or "equal").strip().lower()
    split_type = raw_split_type if raw_split_type in SPLIT_TYPES else "equal"

    # 参与分摊成员
    split_member_ids: list[int] = []
    seen_ids: set[int] = set()
    raw_split_ids = raw.get("split_member_ids")
    if isinstance(raw_split_ids, list):
        for item in raw_split_ids:
            mid = _resolve_member_id(item, active_ids, name_to_id)
            if mid is not None and mid not in seen_ids:
                split_member_ids.append(mid)
                seen_ids.add(mid)
    if not split_member_ids and isinstance(raw.get("split_member_names"), list):
        for item in raw["split_member_names"]:
            mid = _resolve_member_id(item, active_ids, name_to_id)
            if mid is not None and mid not in seen_ids:
                split_member_ids.append(mid)
                seen_ids.add(mid)

    # 分摊明细
    split_details: dict[str, float] | None = None
    raw_details = raw.get("split_details")
    if split_type in {"exact", "shares", "percentage"} and isinstance(raw_details, dict):
        cleaned: dict[str, float] = {}
        for k, v in raw_details.items():
            if isinstance(v, bool):
                continue
            mid = _resolve_member_id(k, active_ids, name_to_id)
            if mid is None:
                continue
            try:
                num = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(num) and num > 0:
                cleaned[str(mid)] = round(num, 2)
        if cleaned:
            split_details = cleaned
            if not split_member_ids:
                split_member_ids = [int(k) for k in cleaned.keys()]

    # 备注、置信度、摘要
    remark = str(raw.get("remark") or "").strip()[:200]
    raw_summary = str(raw.get("raw_summary") or "").strip()[:200]

    confidence: float | None = None
    raw_conf = raw.get("confidence")
    if raw_conf is not None and not isinstance(raw_conf, bool):
        try:
            c = float(raw_conf)
            if math.isfinite(c):
                confidence = round(max(0.0, min(1.0, c)), 2)
        except (TypeError, ValueError):
            confidence = None

    return {
        "amount": amount,
        "currency": currency,
        "category": category,
        "date": bill_date,
        "time": bill_time,
        "payer_member_id": payer_member_id,
        "payer_name": payer_name,
        "split_type": split_type,
        "split_member_ids": split_member_ids or None,
        "split_details": split_details,
        "remark": remark,
        "receipt_image": receipt_image,
        "confidence": confidence,
        "raw_summary": raw_summary,
    }


async def parse_bill_from_text(db: AsyncSession, book_id: int, text: str) -> dict:
    """从自然语言描述解析出账单草稿。"""
    book, members, valid_categories = await _load_book_context(db, book_id)
    ai_cfg = await get_ai_config(db)
    _ensure_ai_configured(ai_cfg)

    system_prompt = _build_system_prompt(book, members, valid_categories)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": text.strip()},
    ]
    raw = await _call_chat_completion(ai_cfg, ai_cfg["text_model"], messages)
    return _normalize_draft(raw, book, members, valid_categories)


async def parse_bill_from_receipt(db: AsyncSession, book_id: int, image_url: str) -> dict:
    """读取本地已上传小票图片并调用视觉模型解析出账单草稿。"""
    book, members, valid_categories = await _load_book_context(db, book_id)
    ai_cfg = await get_ai_config(db)
    _ensure_ai_configured(ai_cfg)
    image_bytes, mime = await _resolve_local_upload_image(image_url)

    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_uri = f"data:{mime};base64,{b64}"

    system_prompt = _build_system_prompt(book, members, valid_categories)
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "请识别这张小票或支付订单截图中的消费信息并按要求输出 JSON。"},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        },
    ]
    raw = await _call_chat_completion(ai_cfg, ai_cfg["vision_model"], messages)
    return _normalize_draft(
        raw, book, members, valid_categories, receipt_image=image_url.strip()
    )
