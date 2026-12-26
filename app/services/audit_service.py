"""账本操作动态日志服务。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import BookAuditLog
from app.models.user import User


async def log_book_action(
    db: AsyncSession,
    book_id: int,
    user: User | None,
    action: str,
    summary: str,
) -> None:
    """记录一条账本变更动态（随当前事务提交）。"""
    log = BookAuditLog(
        book_id=book_id,
        actor_user_id=user.id if user else None,
        actor_name=(user.nickname if user and user.nickname else "成员")[:32],
        action=action[:32],
        summary=summary[:255],
    )
    db.add(log)
    await db.flush()


async def list_audit_logs(db: AsyncSession, book_id: int, limit: int = 50) -> dict:
    """获取账本最近的操作动态（按时间倒序）。"""
    rows = (
        await db.execute(
            select(BookAuditLog)
            .where(BookAuditLog.book_id == book_id)
            .order_by(BookAuditLog.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    return {
        "logs": [
            {
                "id": r.id,
                "actor_user_id": r.actor_user_id,
                "actor_name": r.actor_name,
                "action": r.action,
                "summary": r.summary,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }
