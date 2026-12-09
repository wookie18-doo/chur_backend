import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlmodel.ext.asyncio.session import AsyncSession

from app.dal.account_query import AccountQuery
from app.dal.planned_spent_query import PlannedSpentQuery
from app.dal.spent_query import SpentQuery
from app.dal.user_settings_query import UserSettingsQuery
from app.dal.wishlist_item_query import WishlistItemQuery
from app.db.sql.models.enums import PlannedLink
from app.db.sql.models.planned_spent import PlannedSpent
from app.db.sql.models.spent import Spent
from app.db.sql.models.users import User
from app.db.sql.models.wishlist import WishlistItem
from app.services.exchange_rate_service import ExchangeRateService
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
        self.planned_spent_queries = PlannedSpentQuery(session)
        self.accounts = AccountQuery(session)
        self.user_settings = UserSettingsQuery(session)
        self.exchange_rates = ExchangeRateService(session)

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
        self,
        actor: User,
        *,
        date_from: date,
        date_to: date,
        scope: str = "me",
        planned_link: PlannedLink = PlannedLink.ALL,
    ) -> CompletedSpents:
        """
        Group the spents recorded within a range by category.

        :param actor: user requesting the analytic.
        :param date_from: earliest ``spent_at`` to include, inclusive.
        :param date_to: latest ``spent_at`` to include, inclusive.
        :param scope: ``"me"`` or ``"family"``.
        :param planned_link: only spents attached / not attached to a
            planned spent, or all of them.
        :raises InvalidDateRangeError: if ``date_from`` is after ``date_to``.
        :return: per-category totals with their spents, largest first.
        """
        if date_from > date_to:
            raise InvalidDateRangeError
        owner_ids = await VisibilityService(actor.id, self.session).visible_owner_ids(
            scope=scope
        )
        spents = await self.spents.list_for_range(
            actor.id,
            owner_ids,
            date_from=date_from,
            date_to=date_to,
            planned_link=planned_link,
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

    async def planned_spent_groups(
        self, actor: User, *, date_from: date, date_to: date, scope: str = "me"
    ) -> "PlannedSpentsAnalytic":
        """
        Bucket the spents of a range under their planned spents.

        Plans whose window overlaps the range are listed, plus any plan a
        spent in range is attached to. Spents with no visible planned
        spent go to the ``unknown`` group.

        :param actor: user requesting the analytic.
        :param date_from: earliest date of the range, inclusive.
        :param date_to: latest date of the range, inclusive.
        :param scope: ``"me"`` or ``"family"``.
        :raises InvalidDateRangeError: if ``date_from`` is after ``date_to``.
        :return: planned spents with their items and spents, plus unknown.
        """
        if date_from > date_to:
            raise InvalidDateRangeError
        owner_ids = await VisibilityService(actor.id, self.session).visible_owner_ids(
            scope=scope
        )
        spents = await self.spents.list_for_range(
            actor.id, owner_ids, date_from=date_from, date_to=date_to
        )
        include_ids = {s.planned_spent_id for s in spents if s.planned_spent_id}
        plans = await self.planned_spent_queries.list_for_analytic(
            actor.id,
            owner_ids,
            date_from=date_from,
            date_to=date_to,
            include_ids=include_ids,
        )
        items = (
            await self.wishlist_items.list_for_planned_spents(
                actor.id, {p.id for p in plans}
            )
            if plans
            else []
        )
        items_by_plan: dict[uuid.UUID, list[WishlistItem]] = defaultdict(list)
        for item in items:
            if item.planned_spent_id is not None:
                items_by_plan[item.planned_spent_id].append(item)
        spents_by_plan: dict[uuid.UUID, list[Spent]] = defaultdict(list)
        unknown: list[Spent] = []
        plan_ids = {p.id for p in plans}
        for spent in spents:
            if spent.planned_spent_id in plan_ids:
                spents_by_plan[spent.planned_spent_id].append(spent)
            else:
                unknown.append(spent)
        amounts = await self._amounts_in_profile_currency(actor, spents)
        groups = []
        for plan in sorted(plans, key=_plan_sort_key):
            plan_spents = spents_by_plan[plan.id]
            plan_items = items_by_plan[plan.id]
            spents_total = sum((amounts[s.id] for s in plan_spents), Decimal(0))
            groups.append(
                PlannedSpentGroup(
                    planned_spent=plan,
                    items_total=sum((i.amount for i in plan_items), Decimal(0)),
                    items=plan_items,
                    spents_total=spents_total,
                    spents=plan_spents,
                    remaining=plan.amount - spents_total,
                )
            )
        unknown_total = sum((amounts[s.id] for s in unknown), Decimal(0))
        return PlannedSpentsAnalytic(
            date_from=date_from,
            date_to=date_to,
            planned_total=sum((g.planned_spent.amount for g in groups), Decimal(0)),
            spents_total=sum((g.spents_total for g in groups), Decimal(0))
            + unknown_total,
            groups=groups,
            unknown=UnknownSpents(total=unknown_total, spents=unknown),
        )

    async def _amounts_in_profile_currency(
        self, actor: User, spents: list[Spent]
    ) -> dict[uuid.UUID, Decimal]:
        # A spent whose rate is unavailable counts as zero, not a wrong sum.
        target = (await self.user_settings.get_or_default(actor.id)).currency
        currencies: dict[uuid.UUID, str] = {}
        for account_id in {s.account_id for s in spents}:
            account = await self.accounts.get(account_id)
            if account is not None:
                currencies[account_id] = account.currency
        amounts: dict[uuid.UUID, Decimal] = {}
        for spent in spents:
            converted = await self.exchange_rates.convert(
                spent.amount, currencies.get(spent.account_id, target), target
            )
            amounts[spent.id] = converted if converted is not None else Decimal(0)
        return amounts


@dataclass
class PlannedSpentGroup:
    """One planned spent with its attached items and in-range spents."""

    planned_spent: PlannedSpent
    items_total: Decimal
    items: list[WishlistItem]
    spents_total: Decimal
    spents: list[Spent]
    remaining: Decimal


@dataclass
class UnknownSpents:
    """In-range spents that belong to no visible planned spent."""

    total: Decimal
    spents: list[Spent]


@dataclass
class PlannedSpentsAnalytic:
    """The result of :meth:`AnalyticService.planned_spent_groups`."""

    date_from: date
    date_to: date
    planned_total: Decimal
    spents_total: Decimal
    groups: list[PlannedSpentGroup]
    unknown: UnknownSpents


def _plan_sort_key(plan: PlannedSpent) -> tuple[bool, date, str]:
    start = plan.date_from or plan.date_to
    return (start is None, start or date.min, plan.name)
