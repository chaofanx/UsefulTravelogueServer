"""系统配置业务逻辑 — 关于信息、其他分类 emoji 列表等。"""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.system_config import SystemConfig

# 配置 key 常量
KEY_ABOUT = "about_info"
KEY_OTHER_EMOJIS = "other_emojis"
KEY_EXCHANGE_RATES = "exchange_rates_snapshot"

DEFAULT_ABOUT = (
    "好用旅记是一款简单好用的多人旅行记账工具。\n"
    f"版本：{settings.APP_VERSION}"
)

# 旅行相关常用 emoji，供「其他」分类更换图标
DEFAULT_OTHER_EMOJIS = [
    "📦", "🧳", "🎒", "🗺️", "📷", "🏖️",
    "⛺", "🚠", "🛶", "🎁", "💊", "🧴",
]


async def get_config_value(db: AsyncSession, key: str) -> str | None:
    """读取指定 key 的配置值，不存在时返回 None。"""
    result = await db.execute(select(SystemConfig).where(SystemConfig.key == key))
    config = result.scalar_one_or_none()
    return config.value if config else None


async def set_config_value(db: AsyncSession, key: str, value: str) -> None:
    """写入配置值，存在则更新，不存在则创建。"""
    result = await db.execute(select(SystemConfig).where(SystemConfig.key == key))
    config = result.scalar_one_or_none()
    if config is None:
        config = SystemConfig(key=key, value=value)
        db.add(config)
    else:
        config.value = value
    await db.flush()


async def get_about_info(db: AsyncSession) -> str:
    """获取关于信息，未配置时返回默认文案。"""
    value = await get_config_value(db, KEY_ABOUT)
    return value if value else DEFAULT_ABOUT


async def get_other_emojis(db: AsyncSession) -> list[str]:
    """获取「其他」分类允许的 emoji 列表，未配置时返回默认列表。"""
    value = await get_config_value(db, KEY_OTHER_EMOJIS)
    if not value:
        return DEFAULT_OTHER_EMOJIS
    try:
        emojis = json.loads(value)
        if isinstance(emojis, list) and emojis:
            return [str(e) for e in emojis]
    except (json.JSONDecodeError, TypeError):
        pass
    return DEFAULT_OTHER_EMOJIS


async def set_other_emojis(db: AsyncSession, emojis: list[str]) -> None:
    """保存「其他」分类允许的 emoji 列表。"""
    cleaned = [e.strip() for e in emojis if e and e.strip()]
    await set_config_value(db, KEY_OTHER_EMOJIS, json.dumps(cleaned, ensure_ascii=False))
