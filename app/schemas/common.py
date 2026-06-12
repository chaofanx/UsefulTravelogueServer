"""通用响应模型。"""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """通用 API 响应格式。"""

    code: int = 0
    message: str = "success"
    data: T | None = None
