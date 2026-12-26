"""公费池相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class PoolContributionItem(BaseModel):
    """单条公费充值/退还记录。"""

    id: int
    member_id: int
    nickname: str
    amount: float
    remark: str | None = ""
    created_at: datetime


class CreatePoolContributionRequest(BaseModel):
    """新增公费充值或退还记录请求体。正数充值，负数退还。"""

    member_id: int
    amount: float = Field(..., description="金额，正数为充值入公费，负数为退还")
    remark: str | None = Field(None, max_length=200)


class PoolData(BaseModel):
    """公费池概览数据。"""

    contributions: list[PoolContributionItem] = []
    total_deposited: float = 0
    total_spent: float = 0
    balance: float = 0
