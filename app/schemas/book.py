"""账本相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


class MemberInfo(BaseModel):
    """成员简要信息。"""

    id: int
    user_id: int | None = None
    nickname: str
    avatar: str | None = ""
    avatar_color: str | None = ""

    model_config = {"from_attributes": True}


class InviteCodeResponse(BaseModel):
    """重置邀请码响应。"""

    invite_code: str


class CustomCategoryItem(BaseModel):
    """自定义账单分类。"""

    name: str = Field(..., min_length=1, max_length=16)
    icon: str = Field("📦", max_length=16)


class LockBookRequest(BaseModel):
    """结账锁定/解锁请求体。"""

    locked: bool


class BookDetail(BaseModel):
    """账本详情。"""

    id: int
    creator_id: int
    invite_code: str | None = ""
    title: str
    cover: str | None = ""
    cover_color: str | None = "#4A90D9"
    date: str | None = ""
    start_date: str | None = ""
    end_date: str | None = ""
    ended: bool = False
    vip: bool = False
    base_currency: str = "CNY"
    budget: float | None = None
    is_locked: bool = False
    custom_categories: list[CustomCategoryItem] | None = None
    member_count: int = 0
    total_amount: float = 0
    members: list[MemberInfo] = []
    claimable_members: list[MemberInfo] = []
    member_aliases: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class BookListItem(BaseModel):
    """账本列表项。"""

    id: int
    creator_id: int
    invite_code: str | None = ""
    title: str
    cover: str | None = ""
    cover_color: str | None = "#4A90D9"
    date: str | None = ""
    start_date: str | None = ""
    end_date: str | None = ""
    ended: bool = False
    vip: bool = False
    base_currency: str = "CNY"
    budget: float | None = None
    is_locked: bool = False
    custom_categories: list[CustomCategoryItem] | None = None
    member_count: int = 0
    total_amount: float = 0
    members: list[MemberInfo] = []
    claimable_members: list[MemberInfo] = []
    member_aliases: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class CreateBookRequest(BaseModel):
    """创建账本请求体。"""

    title: str = Field(..., min_length=1, max_length=32, description="账本名称，最长8字")
    cover: str | None = Field(None, description="封面临时路径")
    cover_color: str | None = Field(None, max_length=16, description="封面底色")
    date: str | None = Field(None, max_length=32, description="出行月份，缺省由开始日期推导")
    start_date: str = Field(..., pattern=DATE_PATTERN, description="旅行开始日期 YYYY-MM-DD")
    end_date: str = Field(..., pattern=DATE_PATTERN, description="旅行结束日期 YYYY-MM-DD")


class UpdateBookRequest(BaseModel):
    """更新账本请求体 — 所有字段可选。"""

    title: str | None = Field(None, min_length=1, max_length=32)
    cover: str | None = Field(None, max_length=512)
    cover_color: str | None = Field(None, max_length=16)
    start_date: str | None = Field(None, pattern=DATE_PATTERN)
    end_date: str | None = Field(None, pattern=DATE_PATTERN)
    base_currency: str | None = Field(None, max_length=3)
    budget: float | None = Field(None, ge=0, description="预算金额，传 0 清除预算")
    custom_categories: list[CustomCategoryItem] | None = None


class UpdateBookAliasesRequest(BaseModel):
    """更新成员别名请求体。"""

    member_aliases: dict[str, str] = Field(
        ..., description="成员别名映射 {原名: 别名}"
    )


class BookListData(BaseModel):
    """账本列表响应数据。"""

    books: list[BookListItem]
    total: int
