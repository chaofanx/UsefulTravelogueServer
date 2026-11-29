"""系统与上传相关响应模型。"""

from pydantic import BaseModel


class AboutData(BaseModel):
    """关于信息。"""

    about: str
    version: str


class EmojisData(BaseModel):
    """可选 emoji 列表。"""

    emojis: list[str]


class CategoryItem(BaseModel):
    """账单分类项。"""

    name: str
    icon: str


class CategoriesData(BaseModel):
    """账单分类列表。"""

    categories: list[CategoryItem]


class CurrencyRateItem(BaseModel):
    """币种与汇率项。"""

    code: str
    name: str
    symbol: str
    rate: float


class ExchangeRatesData(BaseModel):
    """币种与汇率列表。"""

    base: str
    updated_at: str
    currencies: list[CurrencyRateItem]


class UploadData(BaseModel):
    """文件上传响应数据。"""

    url: str
