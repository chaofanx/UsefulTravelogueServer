"""Add short-lived TripMap QR approvals and claim sessions.

Revision ID: 015
Revises: 014
"""

import sqlalchemy as sa
from alembic import op

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tripmap_qr_sessions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("poll_digest", sa.String(64), nullable=False),
        sa.Column("trip_id", sa.String(128), nullable=False),
        sa.Column("trip_name", sa.String(128), nullable=False),
        sa.Column("start_date", sa.String(10), nullable=False),
        sa.Column("end_date", sa.String(10), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("approved_book_id", sa.BigInteger(),
                  sa.ForeignKey("books.id", ondelete="SET NULL")),
        sa.Column("approved_creator_id", sa.BigInteger()),
        sa.Column("claimed_at", sa.DateTime()),
        sa.Column("cancelled_at", sa.DateTime()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_digest"),
        sa.UniqueConstraint("poll_digest"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index("ix_tripmap_qr_sessions_expires_at", "tripmap_qr_sessions", ["expires_at"])
    op.create_index("ix_tripmap_qr_sessions_approved_book_id", "tripmap_qr_sessions", ["approved_book_id"])


def downgrade() -> None:
    op.drop_table("tripmap_qr_sessions")
