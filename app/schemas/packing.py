"""行前清单相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class PackingItemResponse(BaseModel):
    """单条清单项。"""

    id: int
    title: str
    scope: str
    owner_user_id: int | None = None
    assignee_member_id: int | None = None
    assignee_nickname: str | None = ""
    checked: bool = False
    created_at: datetime


class CreatePackingItemRequest(BaseModel):
    """新增清单项请求体。"""

    title: str = Field(..., min_length=1, max_length=64)
    scope: str = Field("shared", description="shared=公共物资 / personal=个人行李")
    assignee_member_id: int | None = None


class UpdatePackingItemRequest(BaseModel):
    """更新清单项请求体。"""

    title: str | None = Field(None, min_length=1, max_length=64)
    checked: bool | None = None
    assignee_member_id: int | None = None


class PackingListData(BaseModel):
    """清单列表响应数据。"""

    items: list[PackingItemResponse] = []
