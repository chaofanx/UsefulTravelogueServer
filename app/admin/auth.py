"""后台登录：表单登录 + 签名 Session（取代原先的 HTTP Basic）。"""

import hashlib
import secrets

from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request

from app.core.config import settings


def _same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def session_secret() -> str:
    """由 JWT 密钥派生后台 Session 签名密钥，避免与小程序 token 直接共用同一把。"""
    return hashlib.sha256(f"admin-session:{settings.JWT_SECRET_KEY}".encode()).hexdigest()


class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        username = str(form.get("username", ""))
        password = str(form.get("password", ""))
        if _same(username, settings.ADMIN_USERNAME) and _same(password, settings.ADMIN_PASSWORD):
            request.session.update({"admin": True})
            return True
        return False

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        return bool(request.session.get("admin"))
