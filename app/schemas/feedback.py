"""反馈相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class CreateFeedbackRequest(BaseModel):
    """提交反馈请求体。"""

    type: str = Field(..., min_length=1, max_length=32, description="反馈类型：功能建议/Bug反馈/使用问题/其他")
    content: str = Field(..., min_length=1, max_length=1000, description="反馈内容")


class FeedbackResponse(BaseModel):
    """反馈响应。"""

    id: int
    type: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}
