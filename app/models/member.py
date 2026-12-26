"""账本成员模型。"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class BookMember(Base):
    __tablename__ = "book_members"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    book_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("books.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("users.id"),
        nullable=True,
    )
    nickname: Mapped[str] = mapped_column(String(32), nullable=False)
    avatar: Mapped[str | None] = mapped_column(String(512), nullable=True)
    avatar_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_creator: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("1"), nullable=False
    )
    left_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        server_default=text("CURRENT_TIMESTAMP"),
    )

    # 关系
    book: Mapped["Book"] = relationship("Book", back_populates="members")  # type: ignore[name-defined]
    user: Mapped["User | None"] = relationship("User", lazy="selectin")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<BookMember(id={self.id}, nickname={self.nickname}, book_id={self.book_id})>"
