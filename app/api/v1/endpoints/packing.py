"""行前清单模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.packing import (
    CreatePackingItemRequest,
    PackingItemResponse,
    PackingListData,
    UpdatePackingItemRequest,
)
from app.services.packing_service import (
    create_packing_item,
    delete_packing_item,
    list_packing_items,
    update_packing_item,
)

router = APIRouter()


@router.get(
    "/books/{book_id}/packing",
    response_model=ApiResponse[PackingListData],
    summary="获取行前清单",
)
async def get_packing(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    return ok(await list_packing_items(db, book_id, current_user))


@router.post(
    "/books/{book_id}/packing",
    response_model=ApiResponse[PackingItemResponse],
    summary="新增清单项",
)
async def add_packing(
    book_id: int,
    body: CreatePackingItemRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    data = await create_packing_item(
        db,
        book_id=book_id,
        title=body.title,
        scope=body.scope,
        assignee_member_id=body.assignee_member_id,
        current_user=current_user,
    )
    return ok(data)


@router.put(
    "/books/{book_id}/packing/{item_id}",
    response_model=ApiResponse[PackingItemResponse],
    summary="更新清单项",
)
async def edit_packing(
    book_id: int,
    item_id: int,
    body: UpdatePackingItemRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    data = await update_packing_item(
        db,
        book_id=book_id,
        item_id=item_id,
        title=body.title,
        checked=body.checked,
        assignee_member_id=body.assignee_member_id,
        current_user=current_user,
    )
    return ok(data)


@router.delete(
    "/books/{book_id}/packing/{item_id}",
    response_model=ApiResponse[None],
    summary="删除清单项",
)
async def remove_packing(
    book_id: int,
    item_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    await delete_packing_item(db, book_id, item_id, current_user)
    return ok(message="已删除")
