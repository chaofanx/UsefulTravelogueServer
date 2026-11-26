"""管理后台（SQLAdmin）。挂载在 /admin，表单登录，不进入 OpenAPI。"""

from pathlib import Path

from sqladmin import Admin
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.auth import AdminAuth, session_secret
from app.admin.views import (
    BillAdmin,
    BookAdmin,
    FeedbackAdmin,
    MemberAdmin,
    UserAdmin,
    make_system_view,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def setup_admin(app, engine: AsyncEngine) -> Admin:
    """把后台挂到 app 上。engine 作参数是为了测试时可换成 SQLite。"""
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    admin = Admin(
        app,
        session_maker=session_maker,
        base_url="/admin",
        title="好用旅记 · 管理后台",
        authentication_backend=AdminAuth(secret_key=session_secret()),
        templates_dir=str(TEMPLATES_DIR),
    )
    for view in (UserAdmin, BookAdmin, MemberAdmin, BillAdmin, FeedbackAdmin):
        admin.add_view(view)
    admin.add_view(make_system_view(session_maker))
    return admin
