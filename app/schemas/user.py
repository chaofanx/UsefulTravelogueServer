"""用户相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.statistics import CategoryStat


class WechatLoginRequest(BaseModel):
    """微信登录请求体。"""

    code: str = Field(..., description="wx.login() 返回的临时凭证")
    nickname: str | None = Field(None, max_length=64)
    avatar: str | None = Field(None, max_length=512)


class UserProfile(BaseModel):
    """用户信息。"""

    id: int
    nickname: str | None = None
    avatar: str | None = None
    phone: str | None = None
    vip: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class UserProfileResponse(UserProfile):
    """获取用户信息响应（含账本数）。"""

    book_count: int = 0


class UpdateProfileRequest(BaseModel):
    """更新用户信息请求体。"""

    nickname: str | None = Field(None, max_length=64)
    avatar: str | None = Field(None, max_length=512)


class LoginData(BaseModel):
    """登录返回数据。"""

    token: str
    user: UserProfile


class LoginResponse(BaseModel):
    """登录完整响应。"""

    code: int = 0
    message: str = "success"
    data: LoginData | None = None


class UserYearlyStat(BaseModel):
    """用户年度出行统计。"""

    year: str
    book_count: int
    total_amount: float


class UserStatisticsData(BaseModel):
    """跨账本个人出行与消费统计。"""

    book_count: int = 0
    total_days: int = 0
    total_paid: float = 0
    total_should_pay: float = 0
    bill_count: int = 0
    categories: list[CategoryStat] = []
    yearly_stats: list[UserYearlyStat] = []
