"""账单模型。"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Bill(Base):
    __tablename__ = "bills"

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
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(32), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    # 币种与汇率快照：amount 始终是折算后的人民币；
    # 非人民币账单另存原币种金额和记账时的汇率（1 单位原币种 = exchange_rate 人民币）
    currency: Mapped[str] = mapped_column(
        String(3), default="CNY", server_default=text("'CNY'")
    )
    original_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    exchange_rate: Mapped[float | None] = mapped_column(Numeric(20, 10), nullable=True)
    payer: Mapped[str] = mapped_column(String(32), nullable=False)
    payer_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=True
    )
    # 付款人成员 ID；payer 昵称保留为展示快照和旧客户端兼容
    payer_member_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("book_members.id", ondelete="SET NULL"),
        nullable=True,
    )
    time: Mapped[str | None] = mapped_column(String(8), nullable=True)
    date: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    remark: Mapped[str | None] = mapped_column(String(200), nullable=True)
    split_participants: Mapped[list | None] = mapped_column(
        JSON(), nullable=True, default=None
    )
    split_member_ids: Mapped[list | None] = mapped_column(
        JSON(), nullable=True, default=None
    )
    exclude_from_split: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0")
    )
    split_type: Mapped[str] = mapped_column(
        String(16), default="equal", server_default=text("'equal'"), nullable=False
    )
    split_details: Mapped[dict | None] = mapped_column(
        JSON(), nullable=True, default=None
    )
    receipt_image: Mapped[str | None] = mapped_column(String(512), nullable=True)
    schedule_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("schedules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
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

    # 关系
    book: Mapped["Book"] = relationship("Book", back_populates="bills")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<Bill(id={self.id}, category={self.category}, amount={self.amount})>"
