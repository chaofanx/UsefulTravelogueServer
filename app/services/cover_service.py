"""随机风景封面服务 — 通过 httpx2 异步请求 uapis.cn 随机图接口并转存到本地 uploads。"""

import asyncio
import logging
import uuid

import httpx2 as httpx
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.system_service import get_site_config, get_uapi_config

logger = logging.getLogger(__name__)

# content-type → 扩展名（与允许的图片格式保持一致）
_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


async def _download_random_landscape(
    base_url: str,
    token: str,
    max_upload_size_mb: int = 10,
) -> tuple[bytes, str] | None:
    """异步下载一张随机风景图，返回 (图片字节, 扩展名)；失败返回 None。"""
    url = f"{base_url.rstrip('/')}/api/v1/random/image"
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(
            url,
            params={"category": "landscape"},
            headers={"Authorization": f"Bearer {token}"},
        )
    if resp.status_code != 200:
        logger.warning("随机封面接口返回状态码 %s", resp.status_code)
        return None
    content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    ext = _CONTENT_TYPE_EXT.get(content_type)
    if ext is None:
        logger.warning("随机封面接口返回非图片类型: %s", content_type)
        return None
    if not resp.content:
        logger.warning("随机封面接口返回空内容")
        return None
    if len(resp.content) > max_upload_size_mb * 1024 * 1024:
        logger.warning("随机封面图片超过大小限制 (%d 字节)", len(resp.content))
        return None
    return resp.content, ext


async def fetch_random_landscape_cover(db: AsyncSession) -> str:
    """从后台配置读取 UApi 凭据，获取一张随机风景图并转存到 uploads。

    任何失败（未启用、未配置 token、网络异常、非图片响应等）均返回空字符串，
    调用方按无封面降级处理，不影响主流程。
    """
    uapi_cfg = await get_uapi_config(db)
    if not uapi_cfg["enabled"] or not uapi_cfg["token"]:
        return ""
    site_cfg = await get_site_config(db)
    try:
        result = await _download_random_landscape(
            uapi_cfg["base_url"],
            uapi_cfg["token"],
            site_cfg["max_upload_size_mb"],
        )
    except Exception as e:
        logger.warning("获取随机封面失败: %s", e)
        return ""
    if result is None:
        return ""
    content, ext = result
    filename = f"{uuid.uuid4().hex}{ext}"
    dest = settings.upload_path / filename
    await asyncio.to_thread(dest.write_bytes, content)
    return f"/uploads/{filename}"


async def test_uapi_connection(
    uapi_cfg: dict,
    max_upload_size_mb: int = 10,
) -> tuple[bool, str]:
    """测试后台配置的 UApi 随机封面接口连通性。"""
    token = str(uapi_cfg.get("token") or "").strip()
    if not token:
        return False, "请先填写 UApi Token"
    base_url = str(uapi_cfg.get("base_url") or "https://uapis.cn").strip()
    try:
        result = await _download_random_landscape(base_url, token, max_upload_size_mb)
    except Exception as exc:
        return False, f"连接失败：{exc}"
    if result is None:
        return False, "连接失败：未能获取有效图片，请检查接口地址与 Token"
    content, _ = result
    return True, f"连接成功！成功拉取随机风景图（{max(1, len(content) // 1024)} KB）"


def absolutize_url(request: Request, rel_path: str, public_base_url: str = "") -> str:
    """将相对路径拼为绝对 URL（优先使用后台配置的 public_base_url，否则用 request.base_url）。"""
    base = public_base_url.strip() or str(request.base_url)
    return f"{base.rstrip('/')}{rel_path}"
