"""Added planned_spent table and planned_spent_id links.

Revision ID: a7b8c9d0e1f2
Revises: f5a6b7c8d9e0
Create Date: 2026-12-04 00:00:00.000000

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "a7b8c9d0e1f2"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None

LINKED_TABLES = ("spent", "wishlist_item")


def upgrade() -> None:
    """Run the migration."""
    op.create_table(
        "planned_spent",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=True),
        sa.Column("date_to", sa.Date(), nullable=True),
        sa.Column(
            "visibility",
            postgresql.ENUM(name="visibility", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="planstatus", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "frequency",
            postgresql.ENUM(name="recurrencefrequency", create_type=False),
            nullable=True,
        ),
        sa.Column("repeat_until", sa.Date(), nullable=True),
        sa.Column("repeat_anchor_day", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["category_id"], ["category.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_planned_spent_user_id"), "planned_spent", ["user_id"])
    for table in LINKED_TABLES:
        op.add_column(table, sa.Column("planned_spent_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_planned_spent_id_planned_spent"),
            table,
            "planned_spent",
            ["planned_spent_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(
            op.f(f"ix_{table}_planned_spent_id"), table, ["planned_spent_id"]
        )


def downgrade() -> None:
    """Undo the migration."""
    for table in reversed(LINKED_TABLES):
        op.drop_index(op.f(f"ix_{table}_planned_spent_id"), table_name=table)
        op.drop_constraint(
            op.f(f"fk_{table}_planned_spent_id_planned_spent"),
            table,
            type_="foreignkey",
        )
        op.drop_column(table, "planned_spent_id")
    op.drop_index(op.f("ix_planned_spent_user_id"), table_name="planned_spent")
    op.drop_table("planned_spent")
