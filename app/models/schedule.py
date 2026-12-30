"""行程模型。"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (
        UniqueConstraint(
            "book_id", "tripmap_trip_key", "tripmap_stop_key",
            name="uq_schedules_tripmap_stop",
        ),
    )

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
    location: Mapped[str] = mapped_column(String(100), nullable=False)
    address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    period: Mapped[str | None] = mapped_column(String(8), nullable=True, default="全天")
    # Imported stops retain stable, case-sensitive identity and exact per-day order.
    tripmap_trip_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tripmap_stop_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    sort_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(600), nullable=True)
    date: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    day_of_week: Mapped[str | None] = mapped_column(String(8), nullable=True)
    contributor: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contributor_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), nullable=True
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
    book: Mapped["Book"] = relationship("Book", back_populates="schedules")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<Schedule(id={self.id}, location={self.location}, date={self.date})>"
