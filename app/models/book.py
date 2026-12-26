"""账本模型。"""

import secrets
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def generate_invite_code() -> str:
    """生成 URL 安全的 16 位随机邀请码。"""
    return secrets.token_urlsafe(12)[:16]


class Book(Base):
    __tablename__ = "books"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    creator_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    invite_code: Mapped[str] = mapped_column(
        String(32),
        unique=True,
        nullable=False,
        index=True,
        default=generate_invite_code,
    )
    title: Mapped[str] = mapped_column(String(32), nullable=False)
    cover: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cover_color: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default="#4A90D9"
    )
    date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 旅行范围（YYYY-MM-DD）。历史账本为空，下次编辑时强制补填
    start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    vip: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    base_currency: Mapped[str] = mapped_column(
        String(3), default="CNY", server_default=text("'CNY'"), nullable=False
    )
    budget: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    is_locked: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    custom_categories: Mapped[list | None] = mapped_column(
        JSON(), nullable=True, default=None
    )
    member_aliases: Mapped[dict | None] = mapped_column(
        JSON(), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        server_default=text("CURRENT_TIMESTAMP"),
    )

    # 关系（bills / schedules 保持按需 lazy="select"，避免查账本列表时全量拉取子表）
    creator: Mapped["User"] = relationship("User", lazy="selectin")  # type: ignore[name-defined]
    members: Mapped[list["BookMember"]] = relationship(  # type: ignore[name-defined]
        "BookMember", back_populates="book", lazy="selectin", cascade="all, delete-orphan"
    )
    bills: Mapped[list["Bill"]] = relationship(  # type: ignore[name-defined]
        "Bill", back_populates="book", lazy="select", cascade="all, delete-orphan"
    )
    schedules: Mapped[list["Schedule"]] = relationship(  # type: ignore[name-defined]
        "Schedule", back_populates="book", lazy="select", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Book(id={self.id}, title={self.title})>"
