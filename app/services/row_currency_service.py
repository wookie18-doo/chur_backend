import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol

from sqlmodel.ext.asyncio.session import AsyncSession

from app.dal.currency_query import CurrencyQuery
from app.dal.user_settings_query import UserSettingsQuery
from app.db.sql.models.users import User
from app.services.account_service import UnsupportedCurrencyError
from app.services.exchange_rate_service import ExchangeRateService


class CurrencyConversionUnavailableError(Exception):
    """Raised when no exchange rate exists for a requested conversion."""


class CurrencyWithoutAmountError(Exception):
    """Raised when an update names a currency but not the amount it applies to."""


class CurrencyRow(Protocol):
    """Anything stored with an amount and the currency it is in."""

    id: uuid.UUID
    amount: Decimal
    currency: str


class RowCurrencyService:
    """
    Currency handling shared by spents and incomes.

    On write, turns a request amount into the account's currency. On read,
    converts stored amounts into the viewer's profile currency on the fly.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.currencies = CurrencyQuery(session)
        self.user_settings = UserSettingsQuery(session)
        self.exchange_rates = ExchangeRateService(session)

    async def to_account_currency(
        self, account_currency: str, amount: Decimal, currency: str | None
    ) -> Decimal:
        """
        Express a request amount in the account's currency.

        :param account_currency: currency of the account the row is filed on.
        :param amount: amount as sent by the client.
        :param currency: currency ``amount`` is in; the account's if ``None``.
        :raises UnsupportedCurrencyError: if ``currency`` isn't active.
        :raises CurrencyConversionUnavailableError: if no rate is available.
        :return: ``amount`` in ``account_currency``.
        """
        if currency is None or currency == account_currency:
            return amount
        active = {c.code for c in await self.currencies.list_active()}
        if currency not in active:
            raise UnsupportedCurrencyError
        converted = await self.exchange_rates.convert(
            amount, currency, account_currency
        )
        if converted is None:
            raise CurrencyConversionUnavailableError
        return converted

    async def profile_currency(self, actor: User) -> str:
        """
        Return the currency ``actor`` wants amounts shown in.

        :param actor: the viewer.
        :return: their settings currency.
        """
        return (await self.user_settings.get_or_default(actor.id)).currency

    async def profile_amounts(
        self, actor: User, rows: Sequence[CurrencyRow]
    ) -> dict[uuid.UUID, Decimal | None]:
        """
        Convert stored amounts into ``actor``'s profile currency.

        :param actor: the viewer, whose settings name the target currency.
        :param rows: spents/incomes to convert.
        :return: each row id's converted amount, ``None`` where no exchange
            rate is available.
        """
        target = await self.profile_currency(actor)
        return {
            row.id: await self.exchange_rates.convert(row.amount, row.currency, target)
            for row in rows
        }
