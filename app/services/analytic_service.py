from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlmodel.ext.asyncio.session import AsyncSession

from app.dal.spent_query import SpentQuery
from app.dal.wishlist_item_query import WishlistItemQuery
from app.db.sql.models.spent import Spent
from app.db.sql.models.users import User
from app.db.sql.models.wishlist import WishlistItem
from app.services.visibility_service import VisibilityService


class InvalidDateRangeError(Exception):
    """Raised when ``date_from`` is after ``date_to``."""


@dataclass
class PlannedCategory:
    """Planned wishlist items of one category."""

    category_id: int
    total: Decimal
    items: list[WishlistItem] = field(default_factory=list)


@dataclass
class CompletedCategory:
    """Recorded spents of one category."""

    category_id: int
    total: Decimal
    spents: list[Spent] = field(default_factory=list)


@dataclass
class PlannedSpents:
    """The result of :meth:`AnalyticService.planned_spents`."""

    date_from: date
    date_to: date
    total: Decimal
    categories: list[PlannedCategory]


@dataclass
class CompletedSpents:
    """The result of :meth:`AnalyticService.completed_spents`."""

    date_from: date
    date_to: date
    total: Decimal
    categories: list[CompletedCategory]


class AnalyticService:
    """
    Business logic for the analytic views over planned and real spending.

    Builds its own :class:`~app.dal.spent_query.SpentQuery` and
    :class:`~app.dal.wishlist_item_query.WishlistItemQuery` from the db
    session it's given -- callers never construct a query object
    themselves.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.spents = SpentQuery(session)
        self.wishlist_items = WishlistItemQuery(session)

    async def planned_spents(
        self, actor: User, *, date_from: date, date_to: date, scope: str = "me"
    ) -> PlannedSpents:
        """
        Group the wishlist items planned within a range by category.

        Every item whose planned window overlaps the range counts, in
        any status -- see ``WishlistItemQuery.list_for_range``.

        :param actor: user requesting the analytic.
        :param date_from: earliest date of the range, inclusive.
        :param date_to: latest date of the range, inclusive.
        :param scope: ``"me"`` or ``"family"``.
        :raises InvalidDateRangeError: if ``date_from`` is after ``date_to``.
        :return: per-category totals with their items, largest first.
        """
        if date_from > date_to:
            raise InvalidDateRangeError
        owner_ids = await VisibilityService(actor.id, self.session).visible_owner_ids(
            scope=scope
        )
        items = await self.wishlist_items.list_for_range(
            actor.id, owner_ids, date_from=date_from, date_to=date_to
        )
        groups: dict[int, PlannedCategory] = {}
        for item in items:
            group = groups.setdefault(
                item.category_id, PlannedCategory(item.category_id, Decimal(0))
            )
            group.total += item.amount
            group.items.append(item)
        categories = sorted(groups.values(), key=lambda g: g.total, reverse=True)
        return PlannedSpents(
            date_from=date_from,
            date_to=date_to,
            total=sum((g.total for g in categories), Decimal(0)),
            categories=categories,
        )

    async def completed_spents(
        self, actor: User, *, date_from: date, date_to: date, scope: str = "me"
    ) -> CompletedSpents:
        """
        Group the spents recorded within a range by category.

        :param actor: user requesting the analytic.
        :param date_from: earliest ``spent_at`` to include, inclusive.
        :param date_to: latest ``spent_at`` to include, inclusive.
        :param scope: ``"me"`` or ``"family"``.
        :raises InvalidDateRangeError: if ``date_from`` is after ``date_to``.
        :return: per-category totals with their spents, largest first.
        """
        if date_from > date_to:
            raise InvalidDateRangeError
        owner_ids = await VisibilityService(actor.id, self.session).visible_owner_ids(
            scope=scope
        )
        spents = await self.spents.list_for_range(
            actor.id, owner_ids, date_from=date_from, date_to=date_to
        )
        grouped: dict[int, list[Spent]] = defaultdict(list)
        for spent in spents:
            grouped[spent.category_id].append(spent)
        categories = sorted(
            (
                CompletedCategory(
                    category_id,
                    sum((s.amount for s in rows), Decimal(0)),
                    rows,
                )
                for category_id, rows in grouped.items()
            ),
            key=lambda g: g.total,
            reverse=True,
        )
        return CompletedSpents(
            date_from=date_from,
            date_to=date_to,
            total=sum((g.total for g in categories), Decimal(0)),
            categories=categories,
        )
