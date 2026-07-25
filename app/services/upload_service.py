"""文件上传服务 — 保存图片并返回持久化访问路径。"""

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

# 允许的图片扩展名
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


async def save_upload_file(file: UploadFile) -> str:
    """保存上传的图片文件，返回相对访问路径（/uploads/<filename>）。

    Args:
        file: FastAPI 上传文件对象。

    Returns:
        相对 URL 路径，前端拼接域名后可直接访问。

    Raises:
        HTTPException: 文件类型不允许、大小超限或内容为空时抛出 400。
    """
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": "仅支持 jpg/jpeg/png/gif/webp 格式的图片"},
        )
    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": "文件类型必须是图片"},
        )

    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": "文件内容为空"},
        )
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": f"文件大小不能超过 {settings.MAX_UPLOAD_SIZE_MB}MB"},
        )

    filename = f"{uuid.uuid4().hex}{ext}"
    dest = settings.upload_path / filename
    dest.write_bytes(content)
    return f"/uploads/{filename}"
