"""账本与 TripMap 的授权绑定；仅保存随机凭据的 SHA-256 摘要。"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TripMapLink(Base):
    __tablename__ = "tripmap_links"
    __table_args__ = {
        "mysql_engine": "InnoDB",
        "mysql_charset": "utf8mb4",
        "mysql_collate": "utf8mb4_unicode_ci",
    }

    # 每个账本最多有一条待绑定/有效绑定记录。
    book_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        ForeignKey("books.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    # 记录授权时的创建者，转让/删除旧创建者后旧凭据自动失效。
    creator_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer(), "sqlite"))
    pair_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    pair_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    token_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    trip_id: Mapped[str | None] = mapped_column(String(128))
    trip_name: Mapped[str | None] = mapped_column(String(128))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)
