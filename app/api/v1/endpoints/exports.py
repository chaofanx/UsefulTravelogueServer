"""导出模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.models.user import User
from app.services.export_service import generate_excel

router = APIRouter()


@router.get(
    "/books/{book_id}/export",
    response_class=StreamingResponse,
    summary="导出 Excel",
    description="导出账本数据为 Excel 文件，包含账单明细、分类汇总、分账方案三个工作表。高级会员专属。",
)
async def export_excel(
    book_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """导出 Excel — 统计页点击「导出为 Excel 表格」。"""
    if not current_user.vip:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": "导出 Excel 是高级会员专属功能"},
        )
    excel_bytes = await generate_excel(db, book_id)

    return StreamingResponse(
        excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=travelogue_book_{book_id}.xlsx"
        },
    )
