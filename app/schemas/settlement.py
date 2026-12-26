"""分账相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class SettleUser(BaseModel):
    """分账用户信息。"""

    id: int
    member_id: int | None = None
    user_id: int | None = None
    nickname: str
    avatar: str | None = ""
    avatar_color: str | None = ""


class SettlementItem(BaseModel):
    """单条分账记录。"""

    from_user: SettleUser
    to_user: SettleUser
    amount: float
    description: str


class SettlementData(BaseModel):
    """分账方案数据。"""

    mode: str
    description: str
    settlements: list[SettlementItem]


class TeamTransfer(BaseModel):
    """团队转账记录。"""

    from_name: str = Field(..., alias="from")
    to: str
    amount: float

    model_config = {"populate_by_name": True}


class TeamSettlementData(BaseModel):
    """团队总方案数据。"""

    transfers: list[TeamTransfer]
    total_transfers: int
    total_amount: float


class CreateSettlementRecordRequest(BaseModel):
    """新增结算记录请求体：from 成员已向 to 成员转账。"""

    from_member_id: int
    to_member_id: int
    amount: float = Field(..., gt=0, description="已转账金额，正数")


class SettlementRecordItem(BaseModel):
    """单条结算记录。"""

    id: int
    from_member_id: int
    to_member_id: int
    from_nickname: str
    to_nickname: str
    amount: float
    created_at: datetime

    model_config = {"from_attributes": True}


class SettlementRecordListData(BaseModel):
    """结算记录列表响应数据。"""

    records: list[SettlementRecordItem]
