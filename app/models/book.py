"""账本模型。"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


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

    # 关系
    creator: Mapped["User"] = relationship("User", lazy="selectin")  # type: ignore[name-defined]
    members: Mapped[list["BookMember"]] = relationship(  # type: ignore[name-defined]
        "BookMember", back_populates="book", lazy="selectin", cascade="all, delete-orphan"
    )
    bills: Mapped[list["Bill"]] = relationship(  # type: ignore[name-defined]
        "Bill", back_populates="book", lazy="selectin", cascade="all, delete-orphan"
    )
    schedules: Mapped[list["Schedule"]] = relationship(  # type: ignore[name-defined]
        "Schedule", back_populates="book", lazy="selectin", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Book(id={self.id}, title={self.title})>"
