"""统计相关响应模型。"""

from pydantic import BaseModel


class CategoryStat(BaseModel):
    """分类统计。"""

    name: str
    icon: str | None = ""
    icon_color: str | None = ""
    value: float
    percent: float
    count: int


class MemberStat(BaseModel):
    """成员分摊统计。"""

    member_id: int
    nickname: str
    paid: float
    should_pay: float


class CurrentUserStat(BaseModel):
    """当前登录用户的个人统计。"""

    member_id: int
    nickname: str
    paid: float
    should_pay: float
    net: float


class StatisticsData(BaseModel):
    """统计数据。"""

    total_amount: float
    categories: list[CategoryStat]
    member_stats: list[MemberStat]
    current_user_stats: CurrentUserStat | None = None
