"""行程相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class ScheduleItem(BaseModel):
    """单条行程。"""

    id: int
    location: str
    address: str | None = ""
    latitude: float | None = None
    longitude: float | None = None
    period: str | None = "全天"
    notes: str | None = ""
    date: str
    day_of_week: str | None = ""
    contributor: str | None = ""
    start_time: str | None = None
    sort_order: int | None = None
    tripmap_imported: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class ScheduleGroup(BaseModel):
    """按日期分组的行程。"""

    date: str
    day_of_week: str
    schedules: list[ScheduleItem]


class ScheduleListData(BaseModel):
    """行程列表响应数据。"""

    groups: list[ScheduleGroup]
    total: int = 0


class CreateScheduleRequest(BaseModel):
    """添加行程请求体。"""

    location: str = Field(..., min_length=1, max_length=100, description="目的地名称")
    address: str | None = Field(None, max_length=200)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    period: str | None = Field("全天", max_length=8, description="时段：全天/上午/下午/晚上")
    notes: str | None = Field(None, max_length=600)
    date: str | None = Field(None, max_length=16, description="日期，默认当天")


class UpdateScheduleRequest(BaseModel):
    """更新行程请求体 — 所有字段可选。"""

    location: str | None = Field(None, min_length=1, max_length=100)
    address: str | None = Field(None, max_length=200)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    period: str | None = Field(None, max_length=8)
    notes: str | None = Field(None, max_length=600)
    date: str | None = Field(None, max_length=16)
