"""汇率服务：以人民币为账本基准币种，按需拉取并缓存汇率。

数据源 open.er-api.com（免费、无需 key、每天更新一次、覆盖 160+ 币种）。
缓存在进程内存里，TTL 12 小时；刷新成功后同步持久化快照到 system_configs 表；
刷新失败时优先沿用过期内存缓存，其次读取 DB 兜底快照，都没有才报错。
账单创建时把当时的汇率快照存进账单，之后汇率变化不影响历史账单。
"""

import asyncio
import json
import logging
import time
from decimal import ROUND_HALF_UP, Decimal

import httpx2 as httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.services.system_service import (
    KEY_EXCHANGE_RATES,
    get_config_value,
    set_config_value,
)
from app.utils.constants import BASE_CURRENCY, CURRENCY_MAP

logger = logging.getLogger(__name__)

EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest/CNY"
CACHE_TTL_SECONDS = 12 * 3600

# rates: {币种: 1 人民币可兑换的该币种数量}
_cache: dict = {"rates": None, "updated_at": "", "fetched_at": 0.0}
_lock = asyncio.Lock()


async def _fetch_rates() -> dict:
    """请求汇率接口，返回 {"rates": {...}, "updated_at": str}。"""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(EXCHANGE_RATE_URL)
        resp.raise_for_status()
        data = resp.json()
    if data.get("result") != "success" or not data.get("rates"):
        raise ValueError(f"汇率接口返回异常: {data.get('result')}")
    return {"rates": data["rates"], "updated_at": data.get("time_last_update_utc", "")}


async def _save_snapshot_to_db(db: AsyncSession, snapshot: dict) -> None:
    """尽力将汇率快照持久化到 DB，异常不影响主请求。"""
    try:
        payload = json.dumps(
            {"rates": snapshot["rates"], "updated_at": snapshot["updated_at"]},
            ensure_ascii=False,
        )
        await set_config_value(db, KEY_EXCHANGE_RATES, payload)
    except Exception as e:
        logger.warning("保存汇率快照到数据库失败: %s", e)


async def _load_snapshot_from_db(db: AsyncSession) -> dict | None:
    """从 DB 读取兜底汇率快照。"""
    try:
        raw = await get_config_value(db, KEY_EXCHANGE_RATES)
        if not raw:
            return None
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("rates"):
            return {
                "rates": data["rates"],
                "updated_at": str(data.get("updated_at", "")),
            }
    except Exception as e:
        logger.warning("读取数据库汇率快照失败: %s", e)
    return None


async def _get_snapshot(db: AsyncSession | None = None) -> dict:
    now = time.monotonic()
    if _cache["rates"] and now - _cache["fetched_at"] < CACHE_TTL_SECONDS:
        return _cache
    async with _lock:
        # 等锁期间可能已被其他请求刷新
        if _cache["rates"] and time.monotonic() - _cache["fetched_at"] < CACHE_TTL_SECONDS:
            return _cache
        try:
            fresh = await _fetch_rates()
        except Exception as e:
            logger.warning("获取汇率失败: %s", e)
            if _cache["rates"]:
                return _cache  # 沿用过期内存缓存
            if db is not None:
                persisted = await _load_snapshot_from_db(db)
                if persisted:
                    _cache.update(
                        rates=persisted["rates"],
                        updated_at=persisted["updated_at"],
                        # 保留较短回退窗口以便稍后重试外网
                        fetched_at=time.monotonic() - CACHE_TTL_SECONDS + 60,
                    )
                    return _cache
            raise BadRequestError("汇率服务暂不可用，请稍后重试")
        _cache.update(
            rates=fresh["rates"],
            updated_at=fresh["updated_at"],
            fetched_at=time.monotonic(),
        )
        if db is not None:
            await _save_snapshot_to_db(db, fresh)
        return _cache


def validate_currency(currency: str) -> str:
    """校验并规范化币种代码（大写）。"""
    code = (currency or BASE_CURRENCY).upper()
    if code not in CURRENCY_MAP:
        raise BadRequestError(f"不支持的币种: {code}")
    return code


async def get_rate(
    from_currency: str,
    to_currency: str = BASE_CURRENCY,
    db: AsyncSession | None = None,
) -> Decimal:
    """1 单位 from_currency 折合多少 to_currency。"""
    src = validate_currency(from_currency)
    dst = validate_currency(to_currency)
    if src == dst:
        return Decimal(1)
    snapshot = await _get_snapshot(db=db)
    src_per_cny = Decimal(1) if src == BASE_CURRENCY else snapshot["rates"].get(src)
    dst_per_cny = Decimal(1) if dst == BASE_CURRENCY else snapshot["rates"].get(dst)
    if not src_per_cny:
        raise BadRequestError(f"暂无 {src} 的汇率")
    if not dst_per_cny:
        raise BadRequestError(f"暂无 {dst} 的汇率")
    return (Decimal(str(dst_per_cny)) / Decimal(str(src_per_cny))).quantize(
        Decimal("0.0000000001"), rounding=ROUND_HALF_UP
    )


async def get_rate_to_cny(currency: str, db: AsyncSession | None = None) -> Decimal:
    """1 单位该币种折合多少人民币。"""
    return await get_rate(currency, BASE_CURRENCY, db=db)


def to_base(amount: float, rate: Decimal) -> float:
    """按汇率折算为账本基准币种，四舍五入到分。"""
    value = Decimal(str(amount)) * Decimal(str(rate))
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def to_cny(amount: float, rate: Decimal) -> float:
    """按汇率折算为人民币，四舍五入到分。"""
    value = Decimal(str(amount)) * Decimal(str(rate))
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


async def get_rates_payload(db: AsyncSession | None = None) -> dict:
    """可选币种及其折合人民币的汇率，供记账表单选择币种和预览折算金额。"""
    snapshot = await _get_snapshot(db=db)
    currencies = []
    for code, (name, symbol) in CURRENCY_MAP.items():
        if code == BASE_CURRENCY:
            rate = 1.0
        else:
            per_cny = snapshot["rates"].get(code)
            if not per_cny:
                continue
            rate = float(Decimal(1) / Decimal(str(per_cny)))
        currencies.append({"code": code, "name": name, "symbol": symbol, "rate": rate})
    return {
        "base": BASE_CURRENCY,
        "updated_at": snapshot["updated_at"],
        "currencies": currencies,
    }
