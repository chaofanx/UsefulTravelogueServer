"""用户模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.user import LoginResponse, UpdateProfileRequest, UserProfileResponse, WechatLoginRequest
from app.services.user_service import get_user_profile, update_user_profile, wechat_login

router = APIRouter()


@router.post(
    "/user/login",
    response_model=LoginResponse,
    summary="微信登录",
    description="小程序启动时调用，通过微信 code 换取 openid 并返回 JWT token。",
)
async def login(
    body: WechatLoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """微信登录接口。"""
    token, user = await wechat_login(
        db,
        code=body.code,
        nickname=body.nickname,
        avatar=body.avatar,
    )

    return {
        "code": 0,
        "message": "success",
        "data": {
            "token": token,
            "user": {
                "id": user.id,
                "nickname": user.nickname,
                "avatar": user.avatar or "",
                "phone": user.phone or "",
                "vip": user.vip,
                "created_at": user.created_at,
            },
        },
    }


@router.get(
    "/user/profile",
    response_model=None,
    summary="获取用户信息",
    description="获取当前登录用户的个人资料，包含账本数量。",
)
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取当前用户个人资料。"""
    profile = await get_user_profile(db, current_user)
    return {"code": 0, "message": "success", "data": profile}


@router.put(
    "/user/profile",
    response_model=None,
    summary="更新用户信息",
    description="更新当前用户的昵称和/或头像。",
)
async def update_profile(
    body: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新当前用户个人资料。"""
    profile = await update_user_profile(
        db,
        current_user,
        nickname=body.nickname,
        avatar=body.avatar,
    )
    return {"code": 0, "message": "success", "data": profile}
