import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.api.v1.planned_incomes.schema import RepeatMixin
from app.db.sql.models.enums import PlanStatus, RecurrenceFrequency, Visibility


class PlannedSpentRead(BaseModel):
    """Represents a planned spent returned from the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    category_id: int
    name: str
    amount: Decimal
    date_from: date | None = None
    date_to: date | None = None
    frequency: RecurrenceFrequency | None = None
    repeat_until: date | None = None
    visibility: Visibility
    status: PlanStatus

    @computed_field  # type: ignore[prop-decorator]
    @property
    def repeat(self) -> bool:
        """Whether realising rolls this item forward to its next window."""
        return self.frequency is not None


class PlannedSpentCreate(RepeatMixin):
    """Represents a planned-spent creation payload."""

    name: str
    category_id: int
    amount: Decimal
    date_from: date | None = None
    date_to: date | None = None
    visibility: Visibility = Visibility.PRIVATE


class PlannedSpentUpdate(RepeatMixin):
    """Represents a planned-spent update payload; unset fields are left as-is."""

    name: str | None = None
    category_id: int | None = None
    amount: Decimal | None = None
    date_from: date | None = None
    date_to: date | None = None
    visibility: Visibility | None = None


class PlannedSpentItemsAttach(BaseModel):
    """Represents a request to attach wishlist items to a planned spent."""

    item_ids: list[uuid.UUID] = Field(min_length=1)


class PlannedSpentSpentsAttach(BaseModel):
    """Represents a request to attach existing spents to a planned spent."""

    spent_ids: list[uuid.UUID] = Field(min_length=1)
