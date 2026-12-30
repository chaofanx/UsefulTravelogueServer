"""TripMap 绑定与行程快照同步契约。"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator, model_validator

Id = Annotated[str, StringConstraints(min_length=1, max_length=128)]
TripName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class TripMapStatus(BaseModel):
    linked: bool
    trip_name: str | None = None
    last_synced_at: datetime | None = None


class TripMapPairCode(BaseModel):
    code: str
    expires_at: datetime


class TripMapTripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trip_id: Id
    trip_name: TripName
    start_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("start_date", "end_date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat()

    @model_validator(mode="after")
    def validate_range(self):
        if self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class TripMapLinkRequest(TripMapTripRequest):
    code: SecretStr = Field(..., min_length=22, max_length=22)


class TripMapLinkResponse(BaseModel):
    token: str
    book_id: int
    book_title: str
    start_date: str
    end_date: str


class TripMapStop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: Id
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    address: str | None = Field(None, max_length=200)
    latitude: float | None = Field(None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(None, ge=-180, le=180, allow_inf_nan=False)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    period: Literal["全天", "上午", "下午", "晚上"] = "全天"
    # Notes are local-only. Accept omitted/null/empty for wire compatibility.
    notes: Literal[""] | None = None
    start_time: str | None = Field(None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    sort_order: int = Field(..., ge=0, le=10000, strict=True)

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat()


class TripMapSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trip_id: Id
    trip_name: TripName
    stops: list[TripMapStop] = Field(..., max_length=500)

    @model_validator(mode="after")
    def unique_stop_ids(self):
        if len({stop.external_id for stop in self.stops}) != len(self.stops):
            raise ValueError("行程地点 ID 重复")
        return self


class TripMapSyncResponse(BaseModel):
    created: int
    updated: int
    unchanged: int
    stale: int


# QR pairing uses a public scan code for preview/approval, and a separate private
# polling secret for claim/cancel. A scanned code never grants a TripMap token.
class TripMapQrStartRequest(TripMapTripRequest):
    pass


class TripMapQrStartResponse(BaseModel):
    code: str
    poll_token: str
    expires_at: datetime


class TripMapQrApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book_id: int = Field(..., gt=0, strict=True)
    code: SecretStr = Field(..., min_length=22, max_length=22)


class TripMapQrPreviewResponse(BaseModel):
    trip_name: str
    start_date: str
    end_date: str
    expires_at: datetime


class TripMapQrApprovalResponse(BaseModel):
    approved: bool


class TripMapQrPollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    poll_token: SecretStr = Field(..., min_length=43, max_length=43)


class TripMapQrStatusResponse(BaseModel):
    status: Literal["pending", "linked", "expired", "cancelled"]
    link: TripMapLinkResponse | None = None


class TripMapQrCancelResponse(BaseModel):
    cancelled: bool
