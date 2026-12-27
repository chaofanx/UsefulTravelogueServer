"""文件上传接口。"""

from fastapi import APIRouter, Depends, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.system import UploadData
from app.services.system_service import get_site_config
from app.services.upload_service import save_upload_file

router = APIRouter()


@router.post(
    "/upload",
    response_model=ApiResponse[UploadData],
    summary="上传图片",
    description="上传图片文件（用户头像、账本封面等），返回持久化访问路径。multipart 表单字段名为 file。",
)
@limiter.limit("30/minute")
async def upload_file(
    request: Request,
    file: UploadFile,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """上传单张图片，返回 {url}，如 /uploads/<uuid>.webp。"""
    site_cfg = await get_site_config(db)
    url = await save_upload_file(file, max_upload_size_mb=site_cfg["max_upload_size_mb"])
    return ok({"url": url})
