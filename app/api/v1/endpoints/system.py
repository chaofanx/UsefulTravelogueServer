"""系统信息模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.schemas.common import ApiResponse, ok
from app.schemas.system import AboutData, CategoriesData, EmojisData, ExchangeRatesData
from app.utils.constants import CATEGORY_EMOJI_MAP
from app.services.exchange_rate_service import get_rates_payload
from app.services.system_service import get_about_info, get_other_emojis

router = APIRouter()


@router.get(
    "/system/about",
    response_model=ApiResponse[AboutData],
    summary="获取关于信息",
    description="个人中心「关于」弹窗内容，可在管理后台编辑。",
)
async def about(db: AsyncSession = Depends(get_db)):
    """获取关于信息 — 个人中心点击「关于好用旅记」时调用。"""
    content = await get_about_info(db)
    return ok({"about": content, "version": settings.APP_VERSION})


@router.get(
    "/system/emojis",
    response_model=ApiResponse[EmojisData],
    summary="获取其他分类可选 emoji",
    description="「其他」分类记账时可更换的 emoji 图标列表，可在管理后台配置。",
)
async def other_emojis(db: AsyncSession = Depends(get_db)):
    """获取可选 emoji 列表 — 记一笔选中「其他」分类时调用。"""
    emojis = await get_other_emojis(db)
    return ok({"emojis": emojis})


@router.get(
    "/system/categories",
    response_model=ApiResponse[CategoriesData],
    summary="获取账单分类列表",
    description="记账表单的分类及展示 emoji，顺序即展示顺序。分类名与账单 category 字段一致。",
)
async def categories():
    """获取分类列表 — 小程序记账表单渲染分类时调用，避免前后端各维护一份。"""
    return ok(
        {"categories": [{"name": n, "icon": e} for n, e in CATEGORY_EMOJI_MAP.items()]}
    )


@router.get(
    "/system/exchange-rates",
    response_model=ApiResponse[ExchangeRatesData],
    summary="获取币种与汇率",
    description="可记账币种及其折合人民币的汇率（后端缓存，每天更新）。账单金额以人民币入账，汇率仅用于折算预览。",
)
async def exchange_rates(db: AsyncSession = Depends(get_db)):
    """获取币种与汇率 — 记账表单选择非人民币币种时调用。"""
    return ok(await get_rates_payload(db=db))
