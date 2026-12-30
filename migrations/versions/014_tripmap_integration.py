"""Add book-scoped TripMap links and stable imported schedule identity.

Revision ID: 014
Revises: 013
"""

import sqlalchemy as sa
from alembic import op

revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tripmap_links",
        sa.Column(
            "book_id", sa.BigInteger(),
            sa.ForeignKey("books.id", ondelete="CASCADE"),
            nullable=False, autoincrement=False,
        ),
        sa.Column("creator_id", sa.BigInteger(), nullable=False),
        sa.Column("pair_digest", sa.String(64)),
        sa.Column("pair_expires_at", sa.DateTime()),
        sa.Column("token_digest", sa.String(64)),
        sa.Column("trip_id", sa.String(128)),
        sa.Column("trip_name", sa.String(128)),
        sa.Column("last_synced_at", sa.DateTime()),
        sa.PrimaryKeyConstraint("book_id"),
        sa.UniqueConstraint("pair_digest"),
        sa.UniqueConstraint("token_digest"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.add_column("schedules", sa.Column("tripmap_trip_key", sa.String(64)))
    op.add_column("schedules", sa.Column("tripmap_stop_key", sa.String(64)))
    op.add_column("schedules", sa.Column("start_time", sa.String(5)))
    op.add_column("schedules", sa.Column("sort_order", sa.Integer()))
    op.create_unique_constraint(
        "uq_schedules_tripmap_stop", "schedules",
        ["book_id", "tripmap_trip_key", "tripmap_stop_key"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_schedules_tripmap_stop", "schedules", type_="unique")
    op.drop_column("schedules", "sort_order")
    op.drop_column("schedules", "start_time")
    op.drop_column("schedules", "tripmap_stop_key")
    op.drop_column("schedules", "tripmap_trip_key")
    op.drop_table("tripmap_links")
