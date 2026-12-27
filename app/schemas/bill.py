"""账单相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class BillItem(BaseModel):
    """单条账单。"""

    id: int
    category: str
    icon: str | None = ""
    amount: float = Field(..., description="折算后账本基准币种金额")
    currency: str = "CNY"
    original_amount: float | None = Field(None, description="原币种金额，仅非基准币种账单有值")
    exchange_rate: float | None = Field(None, description="记账时 1 单位原币种折合基准币种")
    payer: str
    payer_member_id: int | None = None
    split_member_ids: list[int] | None = None
    split_type: str = "equal"
    split_details: dict[str, float] | None = None
    receipt_image: str | None = ""
    schedule_id: int | None = None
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
    total: int = 0
    page: int = 1
    size: int = 50
    has_more: bool = False


class CreateBillRequest(BaseModel):
    """添加账单请求体。"""

    category: str = Field(..., description="分类：餐饮/交通/住宿/娱乐/门票/购物/其他")
    amount: float = Field(..., gt=0, description="金额，正数；币种为 currency（默认人民币）")
    currency: str | None = Field(
        None, max_length=3, description="币种代码，默认 CNY；非 CNY 时后端按当前汇率折算人民币"
    )
    payer: str | None = Field(
        None, max_length=32, description="付款人昵称（旧客户端）；与 payer_member_id 至少传一个"
    )
    payer_member_id: int | None = Field(None, description="付款人成员 ID，优先于 payer")
    split_member_ids: list[int] | None = Field(
        None, description="分账参与人成员 ID 列表，优先于 split_participants"
    )
    remark: str | None = Field(None, max_length=200)
    date: str | None = Field(None, max_length=16, description="日期，默认当天")
    time: str | None = Field(None, max_length=8, description="时间，默认当前时分")
    icon: str | None = Field(
        None, max_length=32, description="自定义图标 emoji，仅「其他」分类生效"
    )
    exclude_from_split: bool | None = Field(
        None, description="是否不计入分账（高级会员功能）"
    )
    split_type: str = Field(
        "equal", description="分摊方式：equal/exact/shares/percentage/pool"
    )
    split_details: dict[str, float] | None = Field(
        None, description="按金额/份数/比例分摊时的 {member_id: 数值} 映射"
    )
    receipt_image: str | None = Field(None, max_length=512, description="小票/凭证图片 URL")
    schedule_id: int | None = Field(None, description="关联的行程 ID")
    split_participants: list[str] | None = Field(
        None, description="分账参与人名称列表；null/空 = 全员参与"
    )
    member_aliases: dict[str, str] | None = Field(
        None, description="成员别名映射 {原名: 别名}"
    )

    @model_validator(mode="after")
    def _require_payer(self):
        if self.split_type == "pool":
            return self
        if not self.payer and self.payer_member_id is None:
            raise ValueError("payer 与 payer_member_id 至少传一个")
        return self


class UpdateBillRequest(BaseModel):
    """更新账单请求体 — 所有字段可选。"""

    category: str | None = Field(None, max_length=16)
    amount: float | None = Field(None, gt=0, description="金额，币种为 currency 或账单原币种")
    currency: str | None = Field(
        None, max_length=3, description="币种代码；更换币种时必须同时传 amount"
    )
    payer: str | None = Field(None, max_length=32)
    payer_member_id: int | None = Field(None, description="付款人成员 ID，优先于 payer")
    split_member_ids: list[int] | None = Field(
        None, description="分账参与人成员 ID 列表，优先于 split_participants"
    )
    split_type: str | None = Field(None, description="equal/exact/shares/percentage/pool")
    split_details: dict[str, float] | None = None
    receipt_image: str | None = Field(None, max_length=512)
    schedule_id: int | None = None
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


class ParseBillTextRequest(BaseModel):
    """自然语言解析账单请求体。"""

    text: str = Field(..., min_length=1, max_length=500, description="自然语言记账描述")


class ParseBillReceiptRequest(BaseModel):
    """小票图片 OCR 解析请求体。"""

    image_url: str = Field(
        ..., min_length=1, max_length=512, description="已通过 /upload 上传的小票图片路径或 URL"
    )


class BillDraft(BaseModel):
    """AI 识别生成的账单草稿（前端回填确认后再正式记账）。"""

    amount: float | None = Field(None, description="识别出的金额")
    currency: str = Field("CNY", description="识别出的币种代码")
    category: str = Field("其他", description="归类后的分类名称")
    date: str | None = Field(None, description="消费日期 YYYY-MM-DD")
    time: str | None = Field(None, description="消费时间 HH:MM")
    payer_member_id: int | None = Field(None, description="匹配到的付款人成员 ID")
    payer_name: str | None = Field(None, description="识别出的付款人原文名称")
    split_type: str = Field("equal", description="分摊方式：equal/exact/shares/percentage/pool")
    split_member_ids: list[int] | None = Field(None, description="匹配到的参与分摊成员 ID 列表")
    split_details: dict[str, float] | None = Field(None, description="按金额/份数/比例分摊明细")
    remark: str = Field("", description="识别出的商家或消费备注")
    receipt_image: str | None = Field(None, description="小票凭证图片路径")
    confidence: float | None = Field(None, ge=0, le=1, description="识别置信度 0~1")
    raw_summary: str = Field("", description="模型给出的简短识别说明")
