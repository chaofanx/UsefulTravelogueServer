"""应用配置 — 基于 pydantic-settings 从环境变量加载。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用全局配置，自动从 .env 文件和环境变量加载。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用 ----
    APP_NAME: str = "UsefulTravelogue"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # ---- 数据库 ----
    DATABASE_URL: str = "mysql+asyncmy://travelogue:travelogue123@localhost:3306/travelogue_db"

    # ---- JWT ----
    JWT_SECRET_KEY: str = "change-me-to-a-random-jwt-secret-key"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080  # 7 days

    # ---- 微信小程序 ----
    WECHAT_APP_ID: str = ""
    WECHAT_APP_SECRET: str = ""

    # ---- 管理后台（HTTP Basic 认证）----
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = "admin123"

    # ---- 文件上传 ----
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 10

    # ---- UApi（uapis.cn）随机图接口 ----
    UAPI_BASE_URL: str = "https://uapis.cn"
    UAPI_TOKEN: str = ""  # 为空则跳过随机封面，安全降级

    # ---- 站点对外地址（拼接封面等绝对 URL，为空时回退 request.base_url）----
    PUBLIC_BASE_URL: str = ""

    @property
    def upload_path(self) -> Path:
        p = Path(self.UPLOAD_DIR)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
