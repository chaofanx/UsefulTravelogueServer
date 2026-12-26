"""Pytest 配置与共享 fixtures。"""

import asyncio
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.main import app

# 测试数据库 URL（使用 SQLite 内存数据库简化测试，可选扩展为 MySQL 测试库）
TEST_DATABASE_URL = "sqlite+aiosqlite:///./test.db"


@pytest.fixture(scope="session")
def event_loop():
    """创建事件循环供整个测试 session 使用。"""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def engine():
    """创建测试数据库引擎。"""
    test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield test_engine

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(engine) -> AsyncGenerator[AsyncSession, None]:
    """为每个测试提供独立的数据库会话（事务回滚）。"""
    test_sessionmaker = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False
    )
    async with test_sessionmaker() as session:
        async with session.begin():
            yield session
            await session.rollback()


@pytest.fixture(autouse=True)
def _stub_wechat_dev_mode(monkeypatch):
    """保持测试离线：强制使用微信登录开发模式，避免受本地 .env 真实密钥影响。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "WECHAT_APP_ID", "")
    monkeypatch.setattr(settings, "WECHAT_APP_SECRET", "")


@pytest.fixture(autouse=True)
def _disable_rate_limit(monkeypatch):
    """测试默认关闭限流，避免不同用例之间相互干扰；限流专项测试可自行开启。"""
    from app.core.rate_limit import limiter

    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture(autouse=True)
def _stub_random_cover(monkeypatch):
    """默认桩掉随机封面的外网请求，保持测试离线。

    需要验证随机封面行为的测试可自行再 monkeypatch 覆盖。
    """

    async def _fake_fetch() -> str:
        return ""

    monkeypatch.setattr(
        "app.services.cover_service.fetch_random_landscape_cover", _fake_fetch
    )


@pytest.fixture(autouse=True)
def _stub_exchange_rates(monkeypatch):
    """桩掉汇率接口并重置缓存，保持测试离线。

    rates 为「1 人民币 = N 外币」：JPY 20 → 1 JPY = 0.05 CNY；USD 0.125 → 1 USD = 8 CNY。
    """
    from app.services import exchange_rate_service as svc

    calls = {"n": 0}

    async def _fake_fetch() -> dict:
        calls["n"] += 1
        return {
            "rates": {"CNY": 1, "JPY": 20.0, "USD": 0.125, "VND": 4000.0},
            "updated_at": "test",
        }

    monkeypatch.setattr(svc, "_fetch_rates", _fake_fetch)
    monkeypatch.setattr(
        svc, "_cache", {"rates": None, "updated_at": "", "fetched_at": 0.0}
    )
    return calls


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """创建异步 HTTP 测试客户端，注入测试数据库会话。"""

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
