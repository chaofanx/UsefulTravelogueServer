"""反馈业务逻辑。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feedback import Feedback


async def create_feedback(
    db: AsyncSession,
    user_id: int,
    type: str,
    content: str,
) -> dict:
    """创建用户反馈。

    Args:
        db: 数据库会话。
        user_id: 用户 ID。
        type: 反馈类型。
        content: 反馈内容。

    Returns:
        反馈信息字典。
    """
    feedback = Feedback(
        user_id=user_id,
        type=type,
        content=content,
    )
    db.add(feedback)
    await db.flush()

    return {
        "id": feedback.id,
        "type": feedback.type,
        "content": feedback.content,
        "created_at": feedback.created_at,
    }
