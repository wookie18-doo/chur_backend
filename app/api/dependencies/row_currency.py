"""Wiring for per-row currency conversion."""

from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.dependencies.db import get_db_session
from app.services.row_currency_service import RowCurrencyService


def get_row_currency_service(
    session: AsyncSession = Depends(get_db_session),
) -> RowCurrencyService:
    """
    Build a :class:`~app.services.row_currency_service.RowCurrencyService`.

    :param session: asynchronous database session.
    :return: service instance.
    """
    return RowCurrencyService(session)
