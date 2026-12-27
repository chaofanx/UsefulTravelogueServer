"""系统配置业务逻辑 — 关于信息、其他分类 emoji 列表等。"""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.models.system_config import SystemConfig

# 配置 key 常量
KEY_ABOUT = "about_info"
KEY_OTHER_EMOJIS = "other_emojis"
KEY_EXCHANGE_RATES = "exchange_rates_snapshot"
KEY_AI_CONFIG = "ai_config"
KEY_WECHAT_CONFIG = "wechat_config"
KEY_UAPI_CONFIG = "uapi_config"
KEY_SITE_CONFIG = "site_config"

DEFAULT_AI_CONFIG: dict = {
    "enabled": False,
    "api_base_url": "https://api.openai.com/v1",
    "api_key": "",
    "text_model": "gpt-4o-mini",
    "vision_model": "gpt-4o-mini",
    "timeout_seconds": 30.0,
}

DEFAULT_WECHAT_CONFIG: dict = {
    "app_id": "",
    "app_secret": "",
    "dev_mode_fallback": True,
}

DEFAULT_UAPI_CONFIG: dict = {
    "enabled": True,
    "base_url": "https://uapis.cn",
    "token": "",
}

DEFAULT_SITE_CONFIG: dict = {
    "public_base_url": "",
    "max_upload_size_mb": 10,
}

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


def mask_api_key(api_key: str) -> str:
    """对 API Key 做脱敏展示，避免在后台 HTML 中回显明文。"""
    key = (api_key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


async def get_ai_config(db: AsyncSession) -> dict:
    """从 system_configs 读取 AI 智能记账配置。"""
    cfg = dict(DEFAULT_AI_CONFIG)
    raw = await get_config_value(db, KEY_AI_CONFIG)
    if not raw:
        return cfg
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return cfg
    except (json.JSONDecodeError, TypeError):
        return cfg

    cfg["enabled"] = bool(parsed.get("enabled", False))
    base_url = str(parsed.get("api_base_url") or "").strip()
    cfg["api_base_url"] = base_url or DEFAULT_AI_CONFIG["api_base_url"]
    cfg["api_key"] = str(parsed.get("api_key") or "").strip()
    text_model = str(parsed.get("text_model") or "").strip()
    cfg["text_model"] = text_model or DEFAULT_AI_CONFIG["text_model"]
    vision_model = str(parsed.get("vision_model") or "").strip()
    cfg["vision_model"] = vision_model or cfg["text_model"]
    try:
        timeout = float(parsed.get("timeout_seconds", DEFAULT_AI_CONFIG["timeout_seconds"]))
        cfg["timeout_seconds"] = max(5.0, min(120.0, timeout))
    except (TypeError, ValueError):
        cfg["timeout_seconds"] = DEFAULT_AI_CONFIG["timeout_seconds"]
    return cfg


async def set_ai_config(
    db: AsyncSession,
    *,
    enabled: bool,
    api_base_url: str,
    api_key: str | None = None,
    clear_api_key: bool = False,
    text_model: str = "",
    vision_model: str = "",
    timeout_seconds: float = 30.0,
) -> dict:
    """保存 AI 智能记账配置到 system_configs；api_key 留空则保留原值。"""
    current = await get_ai_config(db)

    base_url = (api_base_url or "").strip() or DEFAULT_AI_CONFIG["api_base_url"]
    if not base_url.startswith(("http://", "https://")):
        raise BadRequestError("API Base URL 必须以 http:// 或 https:// 开头")

    if clear_api_key:
        resolved_key = ""
    elif api_key is not None and api_key.strip():
        resolved_key = api_key.strip()
    else:
        resolved_key = current["api_key"]

    resolved_text = (text_model or "").strip() or DEFAULT_AI_CONFIG["text_model"]
    resolved_vision = (vision_model or "").strip() or resolved_text

    try:
        timeout = max(5.0, min(120.0, float(timeout_seconds)))
    except (TypeError, ValueError):
        timeout = DEFAULT_AI_CONFIG["timeout_seconds"]

    cfg = {
        "enabled": bool(enabled),
        "api_base_url": base_url,
        "api_key": resolved_key,
        "text_model": resolved_text,
        "vision_model": resolved_vision,
        "timeout_seconds": timeout,
    }
    await set_config_value(db, KEY_AI_CONFIG, json.dumps(cfg, ensure_ascii=False))
    return cfg


async def get_wechat_config(db: AsyncSession) -> dict:
    """从 system_configs 读取微信小程序登录配置。"""
    cfg = dict(DEFAULT_WECHAT_CONFIG)
    raw = await get_config_value(db, KEY_WECHAT_CONFIG)
    if not raw:
        return cfg
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return cfg
    except (json.JSONDecodeError, TypeError):
        return cfg

    cfg["app_id"] = str(parsed.get("app_id") or "").strip()
    cfg["app_secret"] = str(parsed.get("app_secret") or "").strip()
    cfg["dev_mode_fallback"] = bool(parsed.get("dev_mode_fallback", True))
    return cfg


async def set_wechat_config(
    db: AsyncSession,
    *,
    app_id: str,
    app_secret: str | None = None,
    clear_app_secret: bool = False,
    dev_mode_fallback: bool = True,
) -> dict:
    """保存微信小程序登录配置；app_secret 留空则保留原值。"""
    current = await get_wechat_config(db)
    if clear_app_secret:
        resolved_secret = ""
    elif app_secret is not None and app_secret.strip():
        resolved_secret = app_secret.strip()
    else:
        resolved_secret = current["app_secret"]

    cfg = {
        "app_id": (app_id or "").strip(),
        "app_secret": resolved_secret,
        "dev_mode_fallback": bool(dev_mode_fallback),
    }
    await set_config_value(db, KEY_WECHAT_CONFIG, json.dumps(cfg, ensure_ascii=False))
    return cfg


async def get_uapi_config(db: AsyncSession) -> dict:
    """从 system_configs 读取 UApi 随机风景封面配置。"""
    cfg = dict(DEFAULT_UAPI_CONFIG)
    raw = await get_config_value(db, KEY_UAPI_CONFIG)
    if not raw:
        return cfg
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return cfg
    except (json.JSONDecodeError, TypeError):
        return cfg

    cfg["enabled"] = bool(parsed.get("enabled", True))
    base_url = str(parsed.get("base_url") or "").strip()
    cfg["base_url"] = base_url or DEFAULT_UAPI_CONFIG["base_url"]
    cfg["token"] = str(parsed.get("token") or "").strip()
    return cfg


async def set_uapi_config(
    db: AsyncSession,
    *,
    enabled: bool,
    base_url: str,
    token: str | None = None,
    clear_token: bool = False,
) -> dict:
    """保存 UApi 随机封面配置；token 留空则保留原值。"""
    current = await get_uapi_config(db)
    resolved_base = (base_url or "").strip() or DEFAULT_UAPI_CONFIG["base_url"]
    if not resolved_base.startswith(("http://", "https://")):
        raise BadRequestError("UApi Base URL 必须以 http:// 或 https:// 开头")

    if clear_token:
        resolved_token = ""
    elif token is not None and token.strip():
        resolved_token = token.strip()
    else:
        resolved_token = current["token"]

    cfg = {
        "enabled": bool(enabled),
        "base_url": resolved_base.rstrip("/"),
        "token": resolved_token,
    }
    await set_config_value(db, KEY_UAPI_CONFIG, json.dumps(cfg, ensure_ascii=False))
    return cfg


async def get_site_config(db: AsyncSession) -> dict:
    """从 system_configs 读取站点对外地址与上传限制配置。"""
    cfg = dict(DEFAULT_SITE_CONFIG)
    raw = await get_config_value(db, KEY_SITE_CONFIG)
    if not raw:
        return cfg
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return cfg
    except (json.JSONDecodeError, TypeError):
        return cfg

    cfg["public_base_url"] = str(parsed.get("public_base_url") or "").strip().rstrip("/")
    try:
        mb = int(parsed.get("max_upload_size_mb", DEFAULT_SITE_CONFIG["max_upload_size_mb"]))
        cfg["max_upload_size_mb"] = max(1, min(50, mb))
    except (TypeError, ValueError):
        cfg["max_upload_size_mb"] = DEFAULT_SITE_CONFIG["max_upload_size_mb"]
    return cfg


async def set_site_config(
    db: AsyncSession,
    *,
    public_base_url: str = "",
    max_upload_size_mb: int = 10,
) -> dict:
    """保存站点对外地址与文件上传大小上限配置。"""
    base_url = (public_base_url or "").strip().rstrip("/")
    if base_url and not base_url.startswith(("http://", "https://")):
        raise BadRequestError("站点对外地址必须以 http:// 或 https:// 开头")

    try:
        mb = max(1, min(50, int(max_upload_size_mb)))
    except (TypeError, ValueError):
        raise BadRequestError("最大上传大小必须是 1~50 之间的整数（MB）")

    cfg = {
        "public_base_url": base_url,
        "max_upload_size_mb": mb,
    }
    await set_config_value(db, KEY_SITE_CONFIG, json.dumps(cfg, ensure_ascii=False))
    return cfg
