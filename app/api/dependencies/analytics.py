"""Wiring for the analytic subsystem."""

from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.dependencies.db import get_db_session
from app.services.analytic_service import AnalyticService


def get_analytic_service(
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticService:
    """
    Build a :class:`~app.services.analytic_service.AnalyticService`.

    :param session: asynchronous database session.
    :return: service instance.
    """
    return AnalyticService(session)
