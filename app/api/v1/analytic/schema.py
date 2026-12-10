import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.api.v1.planned_spents.schema import PlannedSpentRead
from app.api.v1.wishlists.schema import WishlistItemRead
from app.db.sql.models.enums import Visibility


class AnalyticSpentRead(BaseModel):
    """Represents a spent inside an analytic category group."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    account_id: uuid.UUID
    category_id: int
    amount: Decimal
    currency: str
    profile_currency_amount: Decimal | None = None
    description: str | None = None
    spent_at: date
    visibility: Visibility
    wishlist_item_id: uuid.UUID | None = None
    planned_spent_id: uuid.UUID | None = None


class PlannedCategoryRead(BaseModel):
    """Represents one category's planned wishlist items."""

    model_config = ConfigDict(from_attributes=True)

    category_id: int
    total: Decimal
    items: list[WishlistItemRead]


class PlannedSpentsRead(BaseModel):
    """Represents planned spents grouped by category."""

    model_config = ConfigDict(from_attributes=True)

    date_from: date
    date_to: date
    total: Decimal
    categories: list[PlannedCategoryRead]


class CompletedCategoryRead(BaseModel):
    """Represents one category's recorded spents."""

    model_config = ConfigDict(from_attributes=True)

    category_id: int
    total: Decimal
    spents: list[AnalyticSpentRead]


class CompletedSpentsRead(BaseModel):
    """Represents completed spents grouped by category."""

    model_config = ConfigDict(from_attributes=True)

    date_from: date
    date_to: date
    total: Decimal
    categories: list[CompletedCategoryRead]


class PlannedSpentGroupRead(BaseModel):
    """Represents a planned spent with its attached items and spents."""

    model_config = ConfigDict(from_attributes=True)

    planned_spent: PlannedSpentRead
    items_total: Decimal
    items: list[WishlistItemRead]
    spents_total: Decimal
    spents: list[AnalyticSpentRead]
    remaining: Decimal


class UnknownSpentsRead(BaseModel):
    """Represents in-range spents attached to no visible planned spent."""

    model_config = ConfigDict(from_attributes=True)

    total: Decimal
    spents: list[AnalyticSpentRead]


class PlannedSpentsAnalyticRead(BaseModel):
    """Represents the planned-spents analytic for a date range."""

    model_config = ConfigDict(from_attributes=True)

    date_from: date
    date_to: date
    planned_total: Decimal
    spents_total: Decimal
    groups: list[PlannedSpentGroupRead]
    unknown: UnknownSpentsRead
