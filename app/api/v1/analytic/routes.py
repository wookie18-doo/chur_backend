import uuid
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.base.base import RequestUser
from app.api.dependencies.analytics import get_analytic_service
from app.api.dependencies.auth import require_auth
from app.api.v1.analytic.schema import (
    AnalyticSpentRead,
    CompletedSpentsRead,
    PlannedSpentsAnalyticRead,
    PlannedSpentsRead,
)
from app.db.sql.models.enums import PlannedLink
from app.db.sql.models.users import User
from app.services.analytic_service import (
    AnalyticService,
    InvalidDateRangeError,
    PlannedSpents,
)

router = APIRouter(prefix="/analytic", tags=["analytic"])


def _bad_range() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="date_from must not be after date_to.",
    )


@router.get("/category/wishlist/planned", response_model=PlannedSpentsRead)
async def read_planned_spents(
    *,
    date_from: date = Query(...),
    date_to: date = Query(...),
    scope: str = Query("me", pattern="^(me|family)$"),
    user: RequestUser = Depends(require_auth),
    analytic_service: AnalyticService = Depends(get_analytic_service),
) -> PlannedSpents:
    """
    Group the wishlist items planned within a date range by category.

    :param date_from: earliest date of the range, inclusive.
    :param date_to: latest date of the range, inclusive.
    :param scope: ``"me"`` or ``"family"``.
    :param user: the authenticated user.
    :param analytic_service: analytic service.
    :raises HTTPException: 400, if ``date_from`` is after ``date_to``.
    :return: per-category totals with their items.
    """
    try:
        return await analytic_service.planned_spents(
            cast(User, user.unwrap()),
            date_from=date_from,
            date_to=date_to,
            scope=scope,
        )
    except InvalidDateRangeError as exc:
        raise _bad_range() from exc


@router.get("/category/wishlist/completed", response_model=CompletedSpentsRead)
async def read_completed_spents(
    *,
    date_from: date = Query(...),
    date_to: date = Query(...),
    scope: str = Query("me", pattern="^(me|family)$"),
    planned: PlannedLink = Query(PlannedLink.ALL),
    user: RequestUser = Depends(require_auth),
    analytic_service: AnalyticService = Depends(get_analytic_service),
) -> CompletedSpentsRead:
    """
    Group the spents recorded within a date range by category.

    :param date_from: earliest ``spent_at`` to include, inclusive.
    :param date_to: latest ``spent_at`` to include, inclusive.
    :param scope: ``"me"`` or ``"family"``.
    :param planned: ``all``, ``attached`` or ``unattached`` to a planned spent.
    :param user: the authenticated user.
    :param analytic_service: analytic service.
    :raises HTTPException: 400, if ``date_from`` is after ``date_to``.
    :return: per-category totals with their spents.
    """
    try:
        result = await analytic_service.completed_spents(
            cast(User, user.unwrap()),
            date_from=date_from,
            date_to=date_to,
            scope=scope,
            planned_link=planned,
        )
    except InvalidDateRangeError as exc:
        raise _bad_range() from exc
    read = CompletedSpentsRead.model_validate(result)
    _fill_amounts((s for c in read.categories for s in c.spents), result.amounts)
    return read


@router.get("/planned/spents", response_model=PlannedSpentsAnalyticRead)
async def read_planned_spent_groups(
    *,
    date_from: date = Query(...),
    date_to: date = Query(...),
    scope: str = Query("me", pattern="^(me|family)$"),
    user: RequestUser = Depends(require_auth),
    analytic_service: AnalyticService = Depends(get_analytic_service),
) -> PlannedSpentsAnalyticRead:
    """
    Group the spents of a date range under their planned spents.

    :param date_from: earliest date of the range, inclusive.
    :param date_to: latest date of the range, inclusive.
    :param scope: ``"me"`` or ``"family"``.
    :param user: the authenticated user.
    :param analytic_service: analytic service.
    :raises HTTPException: 400, if ``date_from`` is after ``date_to``.
    :return: planned spents with their items and spents, plus ``unknown``.
    """
    try:
        result = await analytic_service.planned_spent_groups(
            cast(User, user.unwrap()),
            date_from=date_from,
            date_to=date_to,
            scope=scope,
        )
    except InvalidDateRangeError as exc:
        raise _bad_range() from exc
    read = PlannedSpentsAnalyticRead.model_validate(result)
    _fill_amounts(
        chain(read.unknown.spents, *(g.spents for g in read.groups)), result.amounts
    )
    return read


def _fill_amounts(
    spents: Iterable[AnalyticSpentRead], amounts: dict[uuid.UUID, Decimal | None]
) -> None:
    for spent in spents:
        spent.profile_currency_amount = amounts.get(spent.id)
