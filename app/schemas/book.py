"""账本相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class MemberInfo(BaseModel):
    """成员简要信息。"""

    id: int
    nickname: str
    avatar: str | None = ""
    avatar_color: str | None = ""

    model_config = {"from_attributes": True}


class BookDetail(BaseModel):
    """账本详情。"""

    id: int
    creator_id: int
    title: str
    cover: str | None = ""
    cover_color: str | None = "#4A90D9"
    date: str | None = ""
    vip: bool = False
    member_count: int = 0
    members: list[MemberInfo] = []
    member_aliases: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class BookListItem(BaseModel):
    """账本列表项。"""

    id: int
    title: str
    cover: str | None = ""
    cover_color: str | None = "#4A90D9"
    date: str | None = ""
    vip: bool = False
    member_count: int = 0
    members: list[MemberInfo] = []
    member_aliases: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class CreateBookRequest(BaseModel):
    """创建账本请求体。"""

    title: str = Field(..., min_length=1, max_length=32, description="账本名称，最长8字")
    cover: str | None = Field(None, description="封面临时路径")
    cover_color: str | None = Field(None, max_length=16, description="封面底色")
    date: str | None = Field(None, max_length=32, description="出行月份")


class UpdateBookRequest(BaseModel):
    """更新账本请求体 — 所有字段可选。"""

    title: str | None = Field(None, min_length=1, max_length=32)
    cover: str | None = Field(None, max_length=512)
    cover_color: str | None = Field(None, max_length=16)


class UpdateBookAliasesRequest(BaseModel):
    """更新成员别名请求体。"""

    member_aliases: dict[str, str] = Field(
        ..., description="成员别名映射 {原名: 别名}"
    )


class BookListData(BaseModel):
    """账本列表响应数据。"""

    books: list[BookListItem]
    total: int
