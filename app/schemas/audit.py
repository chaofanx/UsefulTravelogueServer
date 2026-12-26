"""账本操作动态响应模型。"""

from datetime import datetime

from pydantic import BaseModel


class AuditLogItem(BaseModel):
    id: int
    actor_user_id: int | None = None
    actor_name: str
    action: str
    summary: str
    created_at: datetime


class AuditLogListData(BaseModel):
    logs: list[AuditLogItem] = []
