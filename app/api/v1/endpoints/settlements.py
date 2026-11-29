"""分账模块接口。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.settlement import (
    CreateSettlementRecordRequest,
    SettlementData,
    SettlementRecordItem,
    SettlementRecordListData,
    TeamSettlementData,
)
from app.services.settlement_service import (
    create_record,
    delete_record,
    get_settlements,
    get_team_settlement,
    list_records,
)

router = APIRouter()


@router.get(
    "/books/{book_id}/settlements",
    response_model=ApiResponse[SettlementData],
    summary="获取分账方案",
    description="获取账本的分账方案。mode=smart 智能简化分账；mode=traditional 传统逐人分账。",
)
async def book_settlements(
    book_id: int,
    mode: str = Query("smart", description="分账模式：smart / traditional"),
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """获取分账方案 — 统计页 onLoad 与统计接口并行请求。"""
    data = await get_settlements(db, book_id, mode=mode)
    return ok(data)


@router.get(
    "/books/{book_id}/settlements/team",
    response_model=ApiResponse[TeamSettlementData],
    summary="获取团队总方案",
    description="获取简化版团队总方案。",
)
async def team_settlement(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """获取团队总方案。"""
    data = await get_team_settlement(db, book_id)
    return ok(data)


@router.get(
    "/books/{book_id}/settlements/records",
    response_model=ApiResponse[SettlementRecordListData],
    summary="结算记录列表",
    description="已确认的转账记录，按时间倒序。",
)
async def settlement_records(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """结算记录列表。"""
    return ok(await list_records(db, book_id))


@router.post(
    "/books/{book_id}/settlements/records",
    response_model=ApiResponse[SettlementRecordItem],
    summary="标记已还款",
    description="记录 from 成员已向 to 成员转账，分账方案会相应扣减。",
)
async def add_settlement_record(
    book_id: int,
    body: CreateSettlementRecordRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """标记已还款。"""
    data = await create_record(
        db,
        book_id,
        from_member_id=body.from_member_id,
        to_member_id=body.to_member_id,
        amount=body.amount,
        created_by=current_user.id,
    )
    return ok(data)


@router.delete(
    "/books/{book_id}/settlements/records/{record_id}",
    response_model=ApiResponse[None],
    summary="撤销已还款",
    description="删除一条结算记录。",
)
async def remove_settlement_record(
    book_id: int,
    record_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """撤销已还款。"""
    await delete_record(db, book_id, record_id)
    return ok(message="结算记录已删除")
