"""管理后台路由 — Jinja2 + Bootstrap5 渲染的简易后台页面。

认证方式：HTTP Basic（账号密码见 .env 的 ADMIN_USERNAME / ADMIN_PASSWORD）。
"""

import secrets
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.services import cover_service
from app.services.admin_service import (
    clear_user_resource,
    delete_book_resource,
    delete_member_resource,
    delete_user,
    get_bill_detail,
    list_bills,
    list_book_resources,
    list_feedbacks,
    list_member_resources,
    list_user_resources,
    list_users,
    reset_book_cover,
    set_user_vip,
    update_book_resource,
    update_member_resource,
    update_user_resource,
)
from app.services.bill_service import delete_bill
from app.services.system_service import (
    get_about_info,
    get_other_emojis,
    KEY_ABOUT,
    set_config_value,
    set_other_emojis,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["urlencode"] = lambda s: quote(str(s), safe="")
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
    q: str = "",
    sort: str = "id",
    order: str = "asc",
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    users = await list_users(db, keyword=q, sort=sort, order=order)
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        {
            "active": "users",
            "users": users,
            "q": q.strip(),
            "sort": sort,
            "order": order,
            "message": request.query_params.get("msg"),
        },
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


# ---- 账单管理 ----


@router.get("/bills", include_in_schema=False)
async def admin_bills(
    request: Request,
    q: str = "",
    sort: str = "id",
    order: str = "asc",
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    bills = await list_bills(db, keyword=q, sort=sort, order=order)
    return templates.TemplateResponse(
        request,
        "admin/bills.html",
        {
            "active": "bills",
            "bills": bills,
            "q": q.strip(),
            "sort": sort,
            "order": order,
            "message": request.query_params.get("msg"),
        },
    )


@router.get("/bills/{bill_id}", include_in_schema=False)
async def admin_bill_detail(
    request: Request,
    bill_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        bill = await get_bill_detail(db, bill_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="账单不存在")
    return templates.TemplateResponse(
        request,
        "admin/bill_detail.html",
        {"active": "bills", "bill": bill},
    )


@router.post("/bills/{bill_id}/delete", include_in_schema=False)
async def admin_delete_bill(
    bill_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await delete_bill(db, bill_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="账单不存在")
    return RedirectResponse(url="/admin/bills?msg=账单已删除", status_code=302)


# ---- 资源管理 ----


@router.get("/resources", include_in_schema=False)
async def admin_resources(
    request: Request,
    type: str = "users",
    q: str = "",
    sort: str = "id",
    order: str = "asc",
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    if type not in ("users", "books", "members"):
        type = "users"
    if type == "books":
        rows = await list_book_resources(db, keyword=q, sort=sort, order=order)
    elif type == "members":
        rows = await list_member_resources(db, keyword=q, sort=sort, order=order)
    else:
        rows = await list_user_resources(db, keyword=q, sort=sort, order=order)
    return templates.TemplateResponse(
        request,
        "admin/resources.html",
        {
            "active": "resources",
            "type": type,
            "rows": rows,
            "q": q.strip(),
            "sort": sort,
            "order": order,
            "message": request.query_params.get("msg"),
        },
    )


@router.post("/resources/users/{user_id}/edit", include_in_schema=False)
async def admin_edit_user_resource(
    user_id: int,
    nickname: str = Form(""),
    avatar: str = Form(""),
    phone: str = Form(""),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await update_user_resource(db, user_id, nickname, avatar, phone)
    except LookupError:
        raise HTTPException(status_code=404, detail="用户不存在")
    return RedirectResponse(url="/admin/resources?type=users&msg=用户资料已更新", status_code=302)


@router.post("/resources/users/{user_id}/clear", include_in_schema=False)
async def admin_clear_user_resource(
    user_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await clear_user_resource(db, user_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="用户不存在")
    return RedirectResponse(url="/admin/resources?type=users&msg=用户资料已清空", status_code=302)


@router.post("/resources/books/{book_id}/edit", include_in_schema=False)
async def admin_edit_book_resource(
    book_id: int,
    title: str = Form(""),
    cover: str = Form(""),
    cover_color: str = Form(""),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await update_book_resource(db, book_id, title, cover, cover_color)
    except LookupError:
        raise HTTPException(status_code=404, detail="账本不存在")
    except ValueError as e:
        return RedirectResponse(url=f"/admin/resources?type=books&msg={e}", status_code=302)
    return RedirectResponse(url="/admin/resources?type=books&msg=账本已更新", status_code=302)


@router.post("/resources/books/{book_id}/reset-cover", include_in_schema=False)
async def admin_reset_book_cover(
    book_id: int,
    request: Request,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    """将账本封面重置为 uapis.cn 随机风景图。"""
    rel_cover = await cover_service.fetch_random_landscape_cover()
    if not rel_cover:
        return RedirectResponse(
            url="/admin/resources?type=books&msg=获取随机封面失败，请稍后重试",
            status_code=302,
        )
    try:
        await reset_book_cover(db, book_id, cover_service.absolutize_url(request, rel_cover))
    except LookupError:
        raise HTTPException(status_code=404, detail="账本不存在")
    return RedirectResponse(url="/admin/resources?type=books&msg=封面已重置", status_code=302)


@router.post("/resources/books/{book_id}/delete", include_in_schema=False)
async def admin_delete_book_resource(
    book_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await delete_book_resource(db, book_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="账本不存在")
    return RedirectResponse(
        url="/admin/resources?type=books&msg=账本及其账单、行程、成员已删除", status_code=302
    )


@router.post("/resources/members/{member_id}/edit", include_in_schema=False)
async def admin_edit_member_resource(
    member_id: int,
    nickname: str = Form(""),
    avatar: str = Form(""),
    avatar_color: str = Form(""),
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await update_member_resource(db, member_id, nickname, avatar, avatar_color)
    except LookupError:
        raise HTTPException(status_code=404, detail="成员不存在")
    except ValueError as e:
        return RedirectResponse(url=f"/admin/resources?type=members&msg={e}", status_code=302)
    return RedirectResponse(url="/admin/resources?type=members&msg=成员名片已更新", status_code=302)


@router.post("/resources/members/{member_id}/delete", include_in_schema=False)
async def admin_delete_member_resource(
    member_id: int,
    _: str = Depends(verify_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        await delete_member_resource(db, member_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="成员不存在")
    except ValueError as e:
        return RedirectResponse(url=f"/admin/resources?type=members&msg={e}", status_code=302)
    return RedirectResponse(url="/admin/resources?type=members&msg=成员已删除", status_code=302)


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
