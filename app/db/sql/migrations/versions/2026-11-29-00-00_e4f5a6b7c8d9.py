"""Added description and link to wishlist items.

Revision ID: e4f5a6b7c8d9
Revises: d2e3f4a5b6c7
Create Date: 2026-11-29 00:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e4f5a6b7c8d9"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Run the migration."""
    op.add_column(
        "wishlist_item",
        sa.Column("description", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "wishlist_item",
        sa.Column("link", sa.String(length=2048), nullable=True),
    )


def downgrade() -> None:
    """Undo the migration."""
    op.drop_column("wishlist_item", "link")
    op.drop_column("wishlist_item", "description")
