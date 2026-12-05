import uuid
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from sqlmodel import Field

from app.db.sql.base import Base
from app.db.sql.models.enums import PlanStatus, RecurrenceFrequency, Visibility


class PlannedSpent(Base, table=True):
    """
    A budget bucket for a family duty or goal, over a date window.

    Many wishlist items and many real spents attach to one planned spent
    through their own ``planned_spent_id``; deleting it only clears those
    links. It has no account or realised spent -- it covers many spents.
    """

    __tablename__ = "planned_spent"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    category_id: int = Field(foreign_key="category.id")
    name: str = Field(max_length=200)
    amount: Decimal = Field(sa_column=sa.Column(sa.Numeric(12, 2), nullable=False))
    date_from: date | None = Field(default=None)
    date_to: date | None = Field(default=None)
    visibility: Visibility = Field(default=Visibility.PRIVATE)
    status: PlanStatus = Field(default=PlanStatus.PLANNED)
    # Realising a repeating plan rolls the window forward instead of closing it.
    frequency: RecurrenceFrequency | None = Field(default=None)
    repeat_until: date | None = Field(default=None)
    repeat_anchor_day: int | None = Field(default=None)
