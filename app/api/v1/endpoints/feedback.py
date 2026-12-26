"""反馈模块接口。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.feedback import CreateFeedbackRequest, FeedbackResponse
from app.services.feedback_service import create_feedback

router = APIRouter()


@router.post(
    "/feedback",
    response_model=ApiResponse[FeedbackResponse],
    summary="提交反馈",
    description="用户提交使用反馈或建议。",
)
@limiter.limit("10/minute")
async def submit_feedback(
    request: Request,
    body: CreateFeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """提交反馈 — 设置页意见反馈入口。"""
    data = await create_feedback(
        db,
        user_id=current_user.id,
        type=body.type,
        content=body.content,
    )
    return ok(data)
