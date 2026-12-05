"""Wiring for the planned-spents subsystem."""

from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.dependencies.db import get_db_session
from app.services.planned_spent_service import PlannedSpentService


def get_planned_spent_service(
    session: AsyncSession = Depends(get_db_session),
) -> PlannedSpentService:
    """
    Build a :class:`~app.services.planned_spent_service.PlannedSpentService`.

    :param session: asynchronous database session.
    :return: service instance.
    """
    return PlannedSpentService(session)
