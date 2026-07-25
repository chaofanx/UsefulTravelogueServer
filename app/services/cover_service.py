"""随机风景封面服务 — 通过 uapis.cn 随机图接口获取封面并转存到本地 uploads。

说明：SDK 的 `client.random.get_random_image()` 内部 httpx.Client 不跟随
302 重定向（该接口以 302 跳转链返回图片），会直接返回空字节，因此这里
复用 UapiClient 的配置（base_url / token / timeout）与其内部 httpx.Client，
以 follow_redirects=True 手动跟随跳转下载图片字节。
"""

import asyncio
import logging
import uuid

from fastapi import Request
from uapi import UapiClient

from app.core.config import settings

logger = logging.getLogger(__name__)

# content-type → 扩展名（与 upload_service 允许的扩展名保持一致）
_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def _download_random_landscape() -> tuple[bytes, str] | None:
    """同步下载一张随机风景图，返回 (图片字节, 扩展名)；失败返回 None。"""
    client = UapiClient(settings.UAPI_BASE_URL, token=settings.UAPI_TOKEN, timeout=15.0)
    # 复用 SDK 客户端内部的 httpx.Client（连接池/超时），手动跟随 302 跳转链
    http = client._http._client
    resp = http.get(
        f"{settings.UAPI_BASE_URL.rstrip('/')}/api/v1/random/image",
        params={"category": "landscape"},
        headers={"Authorization": f"Bearer {settings.UAPI_TOKEN}"},
        follow_redirects=True,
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
    if len(resp.content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        logger.warning("随机封面图片超过大小限制 (%d 字节)", len(resp.content))
        return None
    return resp.content, ext


async def fetch_random_landscape_cover() -> str:
    """获取一张随机风景图并转存到 uploads，返回相对访问路径（/uploads/<filename>）。

    任何失败（未配置 token、网络异常、非图片响应等）均返回空字符串，
    调用方按无封面降级处理，不影响主流程。
    """
    if not settings.UAPI_TOKEN:
        return ""
    try:
        result = await asyncio.to_thread(_download_random_landscape)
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


def absolutize_url(request: Request, rel_path: str) -> str:
    """将相对路径拼为绝对 URL（PUBLIC_BASE_URL 优先，否则用 request.base_url）。"""
    base = settings.PUBLIC_BASE_URL or str(request.base_url)
    return f"{base.rstrip('/')}{rel_path}"
