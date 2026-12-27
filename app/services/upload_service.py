"""文件上传服务 — Pillow 魔数校验、EXIF 纠偏、缩放并转存为 WebP。"""

import asyncio
import uuid
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings

# 允许的图片扩展名
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
MAX_IMAGE_EDGE = 1600
WEBP_QUALITY = 85


def _validate_and_compress_to_webp(content: bytes) -> bytes:
    """校验图片真实内容（魔数/结构），按 EXIF 纠偏、限制最大边长并转为 WebP。"""
    try:
        with Image.open(BytesIO(content)) as probe:
            probe.verify()
        with Image.open(BytesIO(content)) as img:
            img = ImageOps.exif_transpose(img)
            if max(img.width, img.height) > MAX_IMAGE_EDGE:
                img.thumbnail(
                    (MAX_IMAGE_EDGE, MAX_IMAGE_EDGE),
                    Image.Resampling.LANCZOS,
                )
            if img.mode in ("RGBA", "LA"):
                converted = img
            elif img.mode == "P":
                converted = img.convert("RGBA")
            else:
                converted = img.convert("RGB")
            buf = BytesIO()
            converted.save(buf, format="WEBP", quality=WEBP_QUALITY, method=4)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise ValueError("无效的图片文件") from exc


async def save_upload_file(file: UploadFile, max_upload_size_mb: int = 10) -> str:
    """保存上传的图片文件（校验并压缩为 WebP），返回相对访问路径（/uploads/<filename>.webp）。"""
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
    max_bytes = max_upload_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": f"文件大小不能超过 {max_upload_size_mb}MB"},
        )

    try:
        webp_bytes = await asyncio.to_thread(_validate_and_compress_to_webp, content)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": "无效的图片文件"},
        )

    filename = f"{uuid.uuid4().hex}.webp"
    dest = settings.upload_path / filename
    await asyncio.to_thread(dest.write_bytes, webp_bytes)
    return f"/uploads/{filename}"
