"""账单相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class BillItem(BaseModel):
    """单条账单。"""

    id: int
    category: str
    icon: str | None = ""
    amount: float
    payer: str
    time: str | None = ""
    date: str | None = ""
    remark: str | None = ""
    exclude_from_split: bool = False
    created_at: datetime
    split_participants: list[str] | None = None
    member_aliases: dict[str, str] | None = None

    model_config = {"from_attributes": True}


class BillGroup(BaseModel):
    """按日期分组的账单。"""

    date: str
    day_of_week: str
    bills: list[BillItem]
    total_out: float = 0
    total_in: float = 0


class BillListData(BaseModel):
    """账单列表响应数据。"""

    groups: list[BillGroup]
    total_amount: float = 0


class CreateBillRequest(BaseModel):
    """添加账单请求体。"""

    category: str = Field(..., description="分类：餐饮/交通/住宿/娱乐/门票/购物/其他")
    amount: float = Field(..., gt=0, description="金额，正数")
    payer: str = Field(..., max_length=32, description="付款人名称")
    remark: str | None = Field(None, max_length=200)
    date: str | None = Field(None, max_length=16, description="日期，默认当天")
    time: str | None = Field(None, max_length=8, description="时间，默认当前时分")
    icon: str | None = Field(
        None, max_length=32, description="自定义图标 emoji，仅「其他」分类生效"
    )
    exclude_from_split: bool | None = Field(
        None, description="是否不计入分账（高级会员功能）"
    )
    split_participants: list[str] | None = Field(
        None, description="分账参与人名称列表；null/空 = 全员参与"
    )
    member_aliases: dict[str, str] | None = Field(
        None, description="成员别名映射 {原名: 别名}"
    )


class UpdateBillRequest(BaseModel):
    """更新账单请求体 — 所有字段可选。"""

    category: str | None = Field(None, max_length=16)
    amount: float | None = Field(None, gt=0)
    payer: str | None = Field(None, max_length=32)
    remark: str | None = Field(None, max_length=200)
    date: str | None = Field(None, max_length=16)
    time: str | None = Field(None, max_length=8)
    icon: str | None = Field(
        None, max_length=32, description="自定义图标 emoji，仅「其他」分类生效"
    )
    exclude_from_split: bool | None = Field(
        None, description="是否不计入分账（高级会员功能）"
    )
    split_participants: list[str] | None = Field(
        None, description="分账参与人名称列表"
    )
    member_aliases: dict[str, str] | None = Field(
        None, description="成员别名映射"
    )
