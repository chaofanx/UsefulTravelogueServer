"""成员相关请求/响应模型。"""

from pydantic import BaseModel, Field


class AddMemberRequest(BaseModel):
    """添加成员请求体。"""

    user_id: int | None = Field(None, description="已注册用户的ID，优先使用")
    nickname: str = Field(..., min_length=1, max_length=32, description="成员名称")


class MemberResponse(BaseModel):
    """成员响应。"""

    id: int
    nickname: str
    avatar: str | None = ""
    avatar_color: str | None = ""

    model_config = {"from_attributes": True}
