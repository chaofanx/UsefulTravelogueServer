"""用户业务逻辑。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User


async def wechat_login(
    db: AsyncSession,
    code: str,
    nickname: str | None = None,
    avatar: str | None = None,
) -> tuple[str, User]:
    """微信登录：通过 code 换取 openid，自动创建或更新用户。

    Args:
        db: 数据库会话。
        code: wx.login() 返回的临时凭证。
        nickname: 用户昵称。
        avatar: 用户头像 URL。

    Returns:
        (JWT token, User) 元组。

    Raises:
        ValueError: 微信 API 调用失败时抛出。
    """
    # 1. 通过微信 API 用 code 换取 openid
    openid = await _exchange_wechat_code(code)

    # 2. 查找或创建用户
    result = await db.execute(select(User).where(User.openid == openid))
    user = result.scalar_one_or_none()

    if user is None:
        user = User(
            openid=openid,
            nickname=nickname,
            avatar=avatar,
        )
        db.add(user)
        await db.flush()
    else:
        # 更新用户信息（如果提供了新的）
        if nickname is not None and nickname != user.nickname:
            user.nickname = nickname
        if avatar is not None and avatar != user.avatar:
            user.avatar = avatar

    # 3. 生成 JWT
    token = create_access_token(data={"user_id": user.id})

    return token, user


async def get_user_profile(db: AsyncSession, user: User) -> dict:
    """获取用户个人资料（含账本数量）。

    Args:
        db: 数据库会话。
        user: 当前用户。

    Returns:
        包含 profile 字段和 book_count 的字典。
    """
    # 统计用户参与的账本数量
    count_result = await db.execute(
        select(func.count(BookMember.id)).where(BookMember.user_id == user.id)
    )
    book_count = count_result.scalar() or 0

    return {
        "id": user.id,
        "nickname": user.nickname,
        "avatar": user.avatar,
        "phone": user.phone or "",
        "vip": user.vip,
        "book_count": book_count,
        "created_at": user.created_at,
    }


async def update_user_profile(
    db: AsyncSession, user: User, nickname: str | None = None, avatar: str | None = None
) -> dict:
    """更新用户个人资料。

    Args:
        db: 数据库会话。
        user: 当前用户。
        nickname: 新昵称。
        avatar: 新头像。

    Returns:
        更新后的 profile 字典。
    """
    if nickname is not None:
        user.nickname = nickname
    if avatar is not None:
        user.avatar = avatar

    await db.flush()
    return await get_user_profile(db, user)


async def _exchange_wechat_code(code: str) -> str:
    """通过微信 code2session 接口换取 openid。

    在开发环境中，如果没有配置微信 AppID，会使用 code 本身做 openid。
    生产环境中必须配置正确的微信 AppID 和 AppSecret。
    """
    if not settings.WECHAT_APP_ID or not settings.WECHAT_APP_SECRET:
        # 开发模式：直接使用 code 作为 openid（方便本地测试）
        return f"dev_openid_{code}"

    import httpx

    url = "https://api.weixin.qq.com/sns/jscode2session"
    params = {
        "appid": settings.WECHAT_APP_ID,
        "secret": settings.WECHAT_APP_SECRET,
        "js_code": code,
        "grant_type": "authorization_code",
    }

    async with httpx.AsyncClient() as client:
        resp = await client.get(url, params=params)
        data = resp.json()

    if "errcode" in data and data["errcode"] != 0:
        raise ValueError(f"微信登录失败: {data.get('errmsg', '未知错误')} (code={data['errcode']})")

    openid: str = data.get("openid", "")
    if not openid:
        raise ValueError("微信登录失败: 未能获取 openid")

    return openid
