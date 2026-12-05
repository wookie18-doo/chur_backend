from datetime import date
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.base.base import RequestUser
from app.api.dependencies.analytics import get_analytic_service
from app.api.dependencies.auth import require_auth
from app.api.v1.analytic.schema import (
    CompletedSpentsRead,
    PlannedSpentsAnalyticRead,
    PlannedSpentsRead,
)
from app.db.sql.models.enums import PlannedLink
from app.db.sql.models.users import User
from app.services.analytic_service import (
    AnalyticService,
    CompletedSpents,
    InvalidDateRangeError,
    PlannedSpents,
    PlannedSpentsAnalytic,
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
) -> CompletedSpents:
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
        return await analytic_service.completed_spents(
            cast(User, user.unwrap()),
            date_from=date_from,
            date_to=date_to,
            scope=scope,
            planned_link=planned,
        )
    except InvalidDateRangeError as exc:
        raise _bad_range() from exc


@router.get("/planned/spents", response_model=PlannedSpentsAnalyticRead)
async def read_planned_spent_groups(
    *,
    date_from: date = Query(...),
    date_to: date = Query(...),
    scope: str = Query("me", pattern="^(me|family)$"),
    user: RequestUser = Depends(require_auth),
    analytic_service: AnalyticService = Depends(get_analytic_service),
) -> PlannedSpentsAnalytic:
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
        return await analytic_service.planned_spent_groups(
            cast(User, user.unwrap()),
            date_from=date_from,
            date_to=date_to,
            scope=scope,
        )
    except InvalidDateRangeError as exc:
        raise _bad_range() from exc
