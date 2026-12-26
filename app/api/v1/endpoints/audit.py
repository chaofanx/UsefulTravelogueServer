"""账本操作动态日志接口。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.schemas.audit import AuditLogListData
from app.schemas.common import ApiResponse, ok
from app.services.audit_service import list_audit_logs

router = APIRouter()


@router.get(
    "/books/{book_id}/audit-logs",
    response_model=ApiResponse[AuditLogListData],
    summary="获取账本操作动态",
)
async def get_audit_logs(
    book_id: int,
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    return ok(await list_audit_logs(db, book_id, limit=limit))
