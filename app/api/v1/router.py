"""API v1 路由聚合。"""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    audit,
    bills,
    books,
    exports,
    feedback,
    members,
    packing,
    pool,
    schedules,
    settlements,
    statistics,
    system,
    tripmap,
    tripmap_qr,
    uploads,
    users,
)

router = APIRouter()

router.include_router(users.router, tags=["用户模块"])
router.include_router(books.router, tags=["账本模块"])
router.include_router(bills.router, tags=["账单模块"])
router.include_router(schedules.router, tags=["行程模块"])
router.include_router(members.router, tags=["成员模块"])
router.include_router(statistics.router, tags=["统计模块"])
router.include_router(settlements.router, tags=["分账模块"])
router.include_router(pool.router, tags=["公费池模块"])
router.include_router(packing.router, tags=["行前清单模块"])
router.include_router(audit.router, tags=["操作动态模块"])
router.include_router(exports.router, tags=["导出模块"])
router.include_router(feedback.router, tags=["反馈模块"])
router.include_router(system.router, tags=["系统模块"])
router.include_router(uploads.router, tags=["上传模块"])
router.include_router(tripmap.router, tags=["TripMap 联动"])
router.include_router(tripmap_qr.router, tags=["TripMap 扫码联动"])
