"""成员相关请求/响应模型。"""

from pydantic import BaseModel, Field


class AddMemberRequest(BaseModel):
    """添加成员请求体。"""

    user_id: int | None = Field(None, description="已注册用户的ID，优先使用")
    nickname: str = Field(..., min_length=1, max_length=32, description="成员名称")


class JoinBookRequest(BaseModel):
    """加入账本请求体（可选）。昵称重名时客户端带上改过的昵称重试。"""

    nickname: str | None = Field(
        None, min_length=1, max_length=32, description="在本账本内使用的昵称，默认用个人资料昵称"
    )


class MemberResponse(BaseModel):
    """成员响应。"""

    id: int
    nickname: str
    avatar: str | None = ""
    avatar_color: str | None = ""

    model_config = {"from_attributes": True}
