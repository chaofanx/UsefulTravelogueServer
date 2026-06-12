"""系统信息模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.services.system_service import get_about_info, get_other_emojis

router = APIRouter()


@router.get(
    "/system/about",
    response_model=None,
    summary="获取关于信息",
    description="个人中心「关于」弹窗内容，可在管理后台编辑。",
)
async def about(db: AsyncSession = Depends(get_db)):
    """获取关于信息 — 个人中心点击「关于好用旅记」时调用。"""
    content = await get_about_info(db)
    return {
        "code": 0,
        "message": "success",
        "data": {"about": content, "version": settings.APP_VERSION},
    }


@router.get(
    "/system/emojis",
    response_model=None,
    summary="获取其他分类可选 emoji",
    description="「其他」分类记账时可更换的 emoji 图标列表，可在管理后台配置。",
)
async def other_emojis(db: AsyncSession = Depends(get_db)):
    """获取可选 emoji 列表 — 记一笔选中「其他」分类时调用。"""
    emojis = await get_other_emojis(db)
    return {"code": 0, "message": "success", "data": {"emojis": emojis}}
