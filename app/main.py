"""FastAPI 应用入口。

使用方式:
  开发: uvicorn app.main:app --reload
  生产: gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app
"""

import time
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

from app.admin import setup_admin
from app.api.v1.router import router as v1_router
from app.core.config import settings
from app.core.database import engine
from app.core.exceptions import (
    BadRequestError,
    ForbiddenError,
    NicknameTakenError,
    NotFoundError,
)
from app.core.logging import configure_logging
from app.core.rate_limit import limiter

configure_logging()
logger = structlog.get_logger("app.http")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理 — 启动时校验配置与初始化资源，关闭时清理。"""
    settings.validate_production_secrets()
    yield
    await engine.dispose()


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    version=settings.APP_VERSION,
    description="好用旅记 — 多人出行记账与分账小程序后端接口",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ---- 限流器 ----
app.state.limiter = limiter

# ---- CORS 跨域配置 ----
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# ---- GZip 压缩 ----
app.add_middleware(GZipMiddleware, minimum_size=1000)


# ---- 请求日志中间件 ----
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/integrations/tripmap/"):
        response.headers["Cache-Control"] = "no-store"
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "http_request",
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=duration_ms,
    )
    return response


# ---- 异常处理器 ----
@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={
            "code": 429,
            "message": "请求过于频繁，请稍后再试",
            "data": None,
        },
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """HTTP 异常处理 — 统一为 {code, message, data} 格式。"""
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.detail.get("code", exc.status_code),
                "message": exc.detail.get("message", str(exc.detail)),
                "data": exc.detail.get("data"),
            },
            headers=exc.headers,
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.status_code,
            "message": str(exc.detail),
            "data": None,
        },
        headers=exc.headers,
    )


def _business_error_handler(status_code: int):
    async def handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=status_code,
            content={"code": status_code, "message": str(exc), "data": None},
        )

    return handler


async def _nickname_taken_handler(request: Request, exc: NicknameTakenError):
    return JSONResponse(
        status_code=409,
        content={
            "code": 409,
            "message": str(exc),
            "data": {"suggested_nickname": exc.suggested},
        },
    )


app.add_exception_handler(NicknameTakenError, _nickname_taken_handler)
app.add_exception_handler(NotFoundError, _business_error_handler(404))
app.add_exception_handler(BadRequestError, _business_error_handler(400))
app.add_exception_handler(ForbiddenError, _business_error_handler(403))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """请求验证异常处理。"""
    errors = exc.errors()
    messages = []
    for err in errors:
        field = ".".join(str(loc) for loc in err["loc"])
        messages.append(f"{field}: {err['msg']}")
    return JSONResponse(
        status_code=422,
        content={
            "code": 422,
            "message": "; ".join(messages),
            "data": None,
        },
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常处理，捕获未预料的服务器错误。"""
    logger.exception("unhandled_exception", path=request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "code": 500,
            "message": f"服务器内部错误: {str(exc)}" if settings.DEBUG else "服务器内部错误",
            "data": None,
        },
    )


# ---- 注册路由 ----
app.include_router(v1_router, prefix="/api/v1")

# ---- 管理后台（SQLAdmin，/admin，表单登录）----
setup_admin(app, engine)

# ---- 静态文件（用户上传的图片）----
app.mount("/uploads", StaticFiles(directory=settings.upload_path), name="uploads")


@app.get("/", include_in_schema=False)
async def root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs",
    }


@app.get("/health", include_in_schema=False)
async def health_check():
    return {"status": "ok"}
