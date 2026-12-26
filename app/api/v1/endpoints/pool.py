"""公费池模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.pool import (
    CreatePoolContributionRequest,
    PoolContributionItem,
    PoolData,
)
from app.services.pool_service import (
    create_pool_contribution,
    delete_pool_contribution,
    list_pool,
)

router = APIRouter()


@router.get(
    "/books/{book_id}/pool",
    response_model=ApiResponse[PoolData],
    summary="获取公费池详情",
)
async def get_pool(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    return ok(await list_pool(db, book_id))


@router.post(
    "/books/{book_id}/pool",
    response_model=ApiResponse[PoolContributionItem],
    summary="新增公费池充值或退还",
)
async def add_pool_contribution(
    book_id: int,
    body: CreatePoolContributionRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    data = await create_pool_contribution(
        db,
        book_id=book_id,
        member_id=body.member_id,
        amount=body.amount,
        remark=body.remark,
        user=current_user,
    )
    return ok(data)


@router.delete(
    "/books/{book_id}/pool/{contrib_id}",
    response_model=ApiResponse[None],
    summary="删除公费池记录",
)
async def remove_pool_contribution(
    book_id: int,
    contrib_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    await delete_pool_contribution(db, book_id, contrib_id, current_user)
    return ok(message="已删除")
