"""管理后台路由 — Jinja2 + Bootstrap5 渲染的简易后台页面。

认证方式：HTTP Basic（账号密码见 .env 的 ADMIN_USERNAME / ADMIN_PASSWORD）。
"""

import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.services.admin_service import (
    delete_user,
    list_feedbacks,
    list_users,
    set_user_vip,
)
from app.services.system_service import (
    get_about_info,
    get_other_emojis,
    KEY_ABOUT,
    set_config_value,
    set_other_emojis,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
security = HTTPBasic()

router = APIRouter()


def verify_admin(credentials: HTTPBasicCredentials = Depends(security)) -> str:
    """HTTP Basic 校验管理员账号密码。"""
    username_ok = secrets.compare_digest(
        credentials.username.encode("utf-8"), settings.ADMIN_USERNAME.encode("utf-8")
    )
    password_ok = secrets.compare_digest(
        credentials.password.encode("utf-8"), settings.ADMIN_PASSWORD.encode("utf-8")
    )
    if not (username_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号或密码错误",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


@router.get("/", include_in_schema=False)
async def admin_index(_: str = Depends(verify_admin)):
    return RedirectResponse(url="/admin/users", status_code=302)


# ---- 用户管理 ----


@router.get("/users", include_in_schema=False)
async def admin_users(
    request: Request,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    users = await list_users(db)
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        {"active": "users", "users": users, "message": request.query_params.get("msg")},
    )


@router.post("/users/{user_id}/vip", include_in_schema=False)
async def admin_toggle_vip(
    user_id: int,
    vip: int = Form(...),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await set_user_vip(db, user_id, bool(vip))
    except LookupError:
        raise HTTPException(status_code=404, detail="用户不存在")
    return RedirectResponse(url="/admin/users?msg=用户类型已更新", status_code=302)


@router.post("/users/{user_id}/delete", include_in_schema=False)
async def admin_delete_user(
    user_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await delete_user(db, user_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="用户不存在")
    return RedirectResponse(url="/admin/users?msg=用户已删除", status_code=302)


# ---- 反馈列表 ----


@router.get("/feedbacks", include_in_schema=False)
async def admin_feedbacks(
    request: Request,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    feedbacks = await list_feedbacks(db)
    return templates.TemplateResponse(
        request,
        "admin/feedbacks.html",
        {"active": "feedbacks", "feedbacks": feedbacks},
    )


# ---- 系统设置 ----


@router.get("/system", include_in_schema=False)
async def admin_system(
    request: Request,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    about = await get_about_info(db)
    emojis = await get_other_emojis(db)
    return templates.TemplateResponse(
        request,
        "admin/system.html",
        {
            "active": "system",
            "about": about,
            "emojis_text": " ".join(emojis),
            "message": request.query_params.get("msg"),
        },
    )


@router.post("/system/about", include_in_schema=False)
async def admin_save_about(
    about: str = Form(...),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    await set_config_value(db, KEY_ABOUT, about.strip())
    return RedirectResponse(url="/admin/system?msg=关于信息已保存", status_code=302)


@router.post("/system/emojis", include_in_schema=False)
async def admin_save_emojis(
    emojis: str = Form(...),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    # 支持空格、逗号、换行分隔
    items = [e for e in emojis.replace("，", " ").replace(",", " ").split() if e]
    if not items:
        return RedirectResponse(url="/admin/system?msg=emoji 列表不能为空", status_code=302)
    await set_other_emojis(db, items)
    return RedirectResponse(url="/admin/system?msg=emoji 列表已保存", status_code=302)
