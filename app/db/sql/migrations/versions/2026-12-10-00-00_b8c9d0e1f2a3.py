"""Added currency to spent and income.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-10 00:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None

TABLES = ("spent", "income")


def upgrade() -> None:
    """Run the migration."""
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "currency", sa.String(3), nullable=False, server_default="EUR"
            ),
        )
        # Existing amounts were entered in their account's currency.
        op.execute(
            f"UPDATE {table} SET currency = account.currency "  # noqa: S608
            f"FROM account WHERE {table}.account_id = account.id"
        )
        op.create_foreign_key(
            op.f(f"fk_{table}_currency_currency"),
            table,
            "currency",
            ["currency"],
            ["code"],
        )


def downgrade() -> None:
    """Undo the migration."""
    for table in reversed(TABLES):
        op.drop_constraint(
            op.f(f"fk_{table}_currency_currency"), table, type_="foreignkey"
        )
        op.drop_column(table, "currency")
