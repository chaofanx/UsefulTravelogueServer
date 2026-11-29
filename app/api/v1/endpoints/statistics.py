"""统计模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.statistics import StatisticsData
from app.services.statistics_service import get_statistics

router = APIRouter()


@router.get(
    "/books/{book_id}/statistics",
    response_model=ApiResponse[StatisticsData],
    summary="获取支出统计",
    description="获取账本的支出统计，包含分类汇总与成员分摊数据。",
)
async def book_statistics(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """获取支出统计 — 统计页 onLoad 调用。"""
    data = await get_statistics(db, book_id, current_user_id=current_user.id)
    return ok(data)
