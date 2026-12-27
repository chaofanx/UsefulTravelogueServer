"""SQLAdmin 视图：用户、账本、成员、账单、反馈、系统设置。

增删改查、搜索、排序、分页由 SQLAdmin 提供；这里只保留必须手写的业务规则：
删除用户/成员要走 service 做级联清理，封面重置、会员升降级是批量动作。
"""

from sqladmin import BaseView, ModelView, action, expose
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.book import Book
from app.models.feedback import Feedback
from app.models.member import BookMember
from app.models.user import User
from app.services import cover_service
from app.services.admin_service import delete_user, reset_book_cover, set_user_vip
from app.services.ai_bill_service import test_ai_connection
from app.services.member_service import remove_member
from app.services.system_service import (
    KEY_ABOUT,
    get_about_info,
    get_ai_config,
    get_other_emojis,
    get_site_config,
    get_uapi_config,
    get_wechat_config,
    mask_api_key,
    set_ai_config,
    set_config_value,
    set_other_emojis,
    set_site_config,
    set_uapi_config,
    set_wechat_config,
)


def _pks(request: Request) -> list[int]:
    return [int(p) for p in request.query_params.get("pks", "").split(",") if p.strip()]


def _back(request: Request, identity: str) -> RedirectResponse:
    target = request.headers.get("Referer") or str(
        request.url_for("admin:list", identity=identity)
    )
    return RedirectResponse(target, status_code=302)


class UserAdmin(ModelView, model=User):
    name = "用户"
    name_plural = "用户管理"
    icon = "fa-solid fa-user"

    column_list = [User.id, User.nickname, User.openid, User.vip, User.created_at]
    column_labels = {
        User.id: "ID",
        User.nickname: "昵称",
        User.openid: "openid",
        User.phone: "手机号",
        User.avatar: "头像",
        User.vip: "高级会员",
        User.created_at: "注册时间",
    }
    column_searchable_list = [User.nickname, User.openid, User.phone]
    column_sortable_list = [User.id, User.vip, User.created_at]
    column_default_sort = [(User.id, False)]
    form_columns = [User.nickname, User.avatar, User.phone, User.vip]
    can_create = False

    async def delete_model(self, request: Request, pk) -> None:
        """级联清理：无人账本整本删除，创建者转移给剩余成员（见 admin_service.delete_user）。"""
        async with self.session_maker(expire_on_commit=False) as session:
            try:
                await delete_user(session, int(pk))
            except NotFoundError:
                return
            await session.commit()

    @action(
        name="set_vip",
        label="升级为高级会员",
        confirmation_message="确定将所选用户升级为高级会员吗？",
        add_in_list=True,
        add_in_detail=True,
    )
    async def set_vip(self, request: Request):
        async with self.session_maker(expire_on_commit=False) as session:
            for pk in _pks(request):
                await set_user_vip(session, pk, True)
            await session.commit()
        return _back(request, self.identity)

    @action(
        name="unset_vip",
        label="降为普通用户",
        confirmation_message="确定将所选用户降为普通用户吗？",
        add_in_list=True,
        add_in_detail=True,
    )
    async def unset_vip(self, request: Request):
        async with self.session_maker(expire_on_commit=False) as session:
            for pk in _pks(request):
                await set_user_vip(session, pk, False)
            await session.commit()
        return _back(request, self.identity)


class BookAdmin(ModelView, model=Book):
    name = "账本"
    name_plural = "账本管理"
    icon = "fa-solid fa-book"

    column_list = [Book.id, Book.title, Book.creator, Book.date, Book.created_at]
    column_details_list = [
        Book.id, Book.title, Book.creator, Book.invite_code, Book.date, Book.start_date, Book.end_date,
        Book.cover, Book.cover_color,
        Book.member_aliases, Book.members, Book.created_at, Book.updated_at,
    ]
    column_labels = {
        Book.id: "ID",
        Book.title: "账本名称",
        Book.creator: "创建者",
        Book.invite_code: "邀请码",
        Book.date: "出行月份",
        Book.start_date: "旅行开始日期",
        Book.end_date: "旅行结束日期",
        Book.cover: "封面",
        Book.cover_color: "底色",
        Book.member_aliases: "成员别名",
        Book.members: "成员",
        Book.created_at: "创建时间",
        Book.updated_at: "更新时间",
    }
    column_searchable_list = [Book.title]
    column_sortable_list = [Book.id, Book.created_at]
    column_default_sort = [(Book.id, False)]
    form_columns = [Book.title, Book.cover, Book.cover_color]
    can_create = False

    @action(
        name="reset_cover",
        label="重置为随机封面",
        confirmation_message="将所选账本的封面重置为随机风景图，确定吗？",
        add_in_list=True,
        add_in_detail=True,
    )
    async def reset_cover(self, request: Request):
        async with self.session_maker(expire_on_commit=False) as session:
            rel = await cover_service.fetch_random_landscape_cover(session)
            if not rel:
                raise HTTPException(status_code=502, detail="获取随机封面失败，请检查后台 UApi 随机封面配置")
            site_cfg = await get_site_config(session)
            url = cover_service.absolutize_url(request, rel, site_cfg["public_base_url"])
            for pk in _pks(request):
                try:
                    await reset_book_cover(session, pk, url)
                except NotFoundError:
                    continue
            await session.commit()
        return _back(request, self.identity)


class MemberAdmin(ModelView, model=BookMember):
    name = "成员名片"
    name_plural = "成员管理"
    icon = "fa-solid fa-user-group"

    column_list = [
        BookMember.id, BookMember.book, BookMember.nickname,
        BookMember.user, BookMember.is_creator, BookMember.is_active, BookMember.joined_at,
    ]
    column_labels = {
        BookMember.id: "ID",
        BookMember.book: "所属账本",
        BookMember.nickname: "昵称",
        BookMember.avatar: "头像",
        BookMember.avatar_color: "头像底色",
        BookMember.user: "关联用户",
        BookMember.is_creator: "创建者",
        BookMember.is_active: "在账本中",
        BookMember.joined_at: "加入时间",
    }
    column_searchable_list = [BookMember.nickname]
    column_sortable_list = [BookMember.id, BookMember.joined_at]
    # 注意：改昵称不会同步修改历史账单里的付款人/分摊昵称文本
    form_columns = [BookMember.nickname, BookMember.avatar, BookMember.avatar_color]
    can_create = False

    async def delete_model(self, request: Request, pk) -> None:
        """走 remove_member：同步清理账单分摊与账本别名，且不可删除创建者。"""
        async with self.session_maker(expire_on_commit=False) as session:
            member = await session.get(BookMember, int(pk))
            if member is None:
                return
            try:
                await remove_member(session, member.book_id, member.id)
            except (BadRequestError, NotFoundError) as e:
                raise HTTPException(status_code=400, detail=str(e))
            await session.commit()


class BillAdmin(ModelView, model=Bill):
    name = "账单"
    name_plural = "账单管理"
    icon = "fa-solid fa-receipt"

    column_list = [
        Bill.id, Bill.book, Bill.category, Bill.amount, Bill.payer,
        Bill.date, Bill.remark, Bill.exclude_from_split,
    ]
    column_labels = {
        Bill.id: "ID",
        Bill.book: "所属账本",
        Bill.category: "分类",
        Bill.amount: "金额",
        Bill.payer: "付款人",
        Bill.date: "日期",
        Bill.time: "时间",
        Bill.remark: "备注",
        Bill.exclude_from_split: "不计入分账",
        Bill.split_participants: "分摊成员",
        Bill.member_aliases: "成员别名",
        Bill.created_at: "创建时间",
    }
    column_searchable_list = [Bill.category, Bill.payer, Bill.remark]
    column_sortable_list = [Bill.id, Bill.amount, Bill.date, Bill.created_at]
    column_default_sort = [(Bill.id, True)]
    can_create = False
    can_edit = False


class FeedbackAdmin(ModelView, model=Feedback):
    name = "反馈"
    name_plural = "反馈列表"
    icon = "fa-solid fa-comment"

    column_list = [Feedback.id, Feedback.user_id, Feedback.type, Feedback.content, Feedback.created_at]
    column_labels = {
        Feedback.id: "ID",
        Feedback.user_id: "用户 ID",
        Feedback.type: "类型",
        Feedback.content: "内容",
        Feedback.created_at: "提交时间",
    }
    column_searchable_list = [Feedback.content]
    column_sortable_list = [Feedback.id, Feedback.created_at]
    column_default_sort = [(Feedback.id, True)]
    can_create = False
    can_edit = False
    can_delete = False


def make_system_view(session_maker):
    """系统设置页（关于信息、「其他」分类 emoji）。需要闭包持有 session_maker。"""

    class SystemView(BaseView):
        name = "系统设置"
        icon = "fa-solid fa-gear"

        @expose("/system", methods=["GET", "POST"])
        async def system(self, request: Request):
            message = None
            message_type = "info"
            async with session_maker(expire_on_commit=False) as session:
                if request.method == "POST":
                    form = await request.form()
                    if "about" in form:
                        await set_config_value(session, KEY_ABOUT, str(form["about"]).strip())
                        await session.commit()
                        message = "关于信息已保存"
                        message_type = "success"
                    elif "emojis" in form:
                        raw = str(form["emojis"]).replace("，", " ").replace(",", " ")
                        items = [e for e in raw.split() if e]
                        if items:
                            await set_other_emojis(session, items)
                            await session.commit()
                            message = "emoji 列表已保存"
                            message_type = "success"
                        else:
                            message = "emoji 列表不能为空"
                            message_type = "danger"
                    elif form.get("section") == "wechat":
                        await set_wechat_config(
                            session,
                            app_id=str(form.get("wechat_app_id") or ""),
                            app_secret=str(form.get("wechat_app_secret") or ""),
                            clear_app_secret=form.get("clear_wechat_secret") == "on",
                            dev_mode_fallback=form.get("wechat_dev_mode_fallback") == "on",
                        )
                        await session.commit()
                        message = "微信小程序登录配置已保存，立即生效"
                        message_type = "success"
                    elif form.get("section") == "uapi":
                        try:
                            saved_uapi = await set_uapi_config(
                                session,
                                enabled=form.get("uapi_enabled") == "on",
                                base_url=str(form.get("uapi_base_url") or ""),
                                token=str(form.get("uapi_token") or ""),
                                clear_token=form.get("clear_uapi_token") == "on",
                            )
                            await session.commit()
                            if form.get("uapi_action") == "test":
                                site_cfg_cur = await get_site_config(session)
                                ok_conn, detail = await cover_service.test_uapi_connection(
                                    saved_uapi, site_cfg_cur["max_upload_size_mb"]
                                )
                                message = f"随机封面配置已保存；{detail}"
                                message_type = "success" if ok_conn else "danger"
                            else:
                                message = "随机封面配置已保存，立即生效"
                                message_type = "success"
                        except BadRequestError as e:
                            message = str(e)
                            message_type = "danger"
                    elif form.get("section") == "site":
                        max_mb_raw = str(form.get("max_upload_size_mb") or "10").strip()
                        try:
                            max_mb_val = int(max_mb_raw)
                            await set_site_config(
                                session,
                                public_base_url=str(form.get("public_base_url") or ""),
                                max_upload_size_mb=max_mb_val,
                            )
                            await session.commit()
                            message = "站点与上传配置已保存，立即生效"
                            message_type = "success"
                        except (ValueError, BadRequestError) as e:
                            message = str(e) if isinstance(e, BadRequestError) else "最大上传大小必须是 1~50 之间的整数（MB）"
                            message_type = "danger"
                    elif form.get("section") == "ai":
                        timeout_raw = str(form.get("ai_timeout_seconds") or "30").strip()
                        try:
                            timeout_val = float(timeout_raw)
                        except ValueError:
                            timeout_val = None
                        if timeout_val is None:
                            message = "超时时间必须是数字"
                            message_type = "danger"
                        else:
                            try:
                                saved_cfg = await set_ai_config(
                                    session,
                                    enabled=form.get("ai_enabled") == "on",
                                    api_base_url=str(form.get("ai_api_base_url") or ""),
                                    api_key=str(form.get("ai_api_key") or ""),
                                    clear_api_key=form.get("clear_api_key") == "on",
                                    text_model=str(form.get("ai_text_model") or ""),
                                    vision_model=str(form.get("ai_vision_model") or ""),
                                    timeout_seconds=timeout_val,
                                )
                                await session.commit()
                                if form.get("ai_action") == "test":
                                    ok_conn, detail = await test_ai_connection(saved_cfg)
                                    message = f"AI 配置已保存；{detail}"
                                    message_type = "success" if ok_conn else "danger"
                                else:
                                    message = "AI 智能记账配置已保存，立即生效"
                                    message_type = "success"
                            except BadRequestError as e:
                                message = str(e)
                                message_type = "danger"
                about = await get_about_info(session)
                emojis = await get_other_emojis(session)
                ai_cfg = await get_ai_config(session)
                wechat_cfg = await get_wechat_config(session)
                uapi_cfg = await get_uapi_config(session)
                site_cfg = await get_site_config(session)
            return await self.templates.TemplateResponse(
                request,
                "system.html",
                context={
                    "about": about,
                    "emojis_text": " ".join(emojis),
                    "ai_enabled": ai_cfg["enabled"],
                    "ai_api_base_url": ai_cfg["api_base_url"],
                    "ai_text_model": ai_cfg["text_model"],
                    "ai_vision_model": ai_cfg["vision_model"],
                    "ai_timeout_seconds": ai_cfg["timeout_seconds"],
                    "ai_has_key": bool(ai_cfg["api_key"]),
                    "ai_api_key_masked": mask_api_key(ai_cfg["api_key"]),
                    "wechat_app_id": wechat_cfg["app_id"],
                    "wechat_has_secret": bool(wechat_cfg["app_secret"]),
                    "wechat_secret_masked": mask_api_key(wechat_cfg["app_secret"]),
                    "wechat_dev_mode_fallback": wechat_cfg["dev_mode_fallback"],
                    "uapi_enabled": uapi_cfg["enabled"],
                    "uapi_base_url": uapi_cfg["base_url"],
                    "uapi_has_token": bool(uapi_cfg["token"]),
                    "uapi_token_masked": mask_api_key(uapi_cfg["token"]),
                    "public_base_url": site_cfg["public_base_url"],
                    "max_upload_size_mb": site_cfg["max_upload_size_mb"],
                    "message": message,
                    "message_type": message_type,
                },
            )

    return SystemView
