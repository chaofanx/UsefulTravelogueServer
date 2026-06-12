"""分账模块接口。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.services.settlement_service import get_settlements, get_team_settlement

router = APIRouter()


@router.get(
    "/books/{book_id}/settlements",
    response_model=None,
    summary="获取分账方案",
    description="获取账本的分账方案。mode=smart 智能简化分账；mode=traditional 传统逐人分账。",
)
async def book_settlements(
    book_id: int,
    mode: str = Query("smart", description="分账模式：smart / traditional"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取分账方案 — 统计页 onLoad 与统计接口并行请求。"""
    data = await get_settlements(db, book_id, mode=mode)
    return {"code": 0, "message": "success", "data": data}


@router.get(
    "/books/{book_id}/settlements/team",
    response_model=None,
    summary="获取团队总方案",
    description="获取简化版团队总方案。",
)
async def team_settlement(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取团队总方案。"""
    data = await get_team_settlement(db, book_id)
    return {"code": 0, "message": "success", "data": data}
