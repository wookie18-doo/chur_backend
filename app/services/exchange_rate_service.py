from datetime import date
from decimal import Decimal
from typing import Any

import httpx
from sqlmodel.ext.asyncio.session import AsyncSession

from app.config.settings import settings
from app.dal.currency_query import CurrencyQuery
from app.dal.exchange_rate_query import ExchangeRateQuery


class ExchangeRateFetchError(Exception):
    """Raised when the exchange-rate provider reports a failure."""


class NoExchangeRateAvailableError(Exception):
    """Raised when a currency has no stored rate yet."""


class ExchangeRateService:
    """
    Keeps daily exchange rates up to date for every provider currency.

    The provider's currency list also extends the ``currency`` table.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.currencies = CurrencyQuery(session)
        self.rates = ExchangeRateQuery(session)
        self._rate_cache: dict[str, Decimal | None] = {}

    async def refresh_rates(self, *, today: date | None = None) -> list[str]:
        """
        Fetch today's rates for every currency the provider knows and store them.

        Currencies the provider quotes but the db lacks are added first.

        :param today: the rates' ``as_of`` date; defaults to today.
        :raises ExchangeRateFetchError: if the provider reports a failure,
            so a whole day's failed refresh surfaces instead of vanishing.
        :return: codes of the currencies newly added to the db.
        """
        quotes = await self._fetch_quotes()
        added, _ = await self._store_quotes(quotes, today or date.today())
        return added

    async def latest_rate(self, currency_code: str) -> Decimal:
        """
        Return the latest stored rate of a currency against the base.

        :param currency_code: currency to look up.
        :raises NoExchangeRateAvailableError: if nothing was ever fetched.
        :return: ``1`` for the base currency itself, else the newest rate.
        """
        base = settings.exchange_rate_base_currency
        if currency_code == base:
            return Decimal(1)
        row = await self.rates.latest(currency_code, base)
        if row is None:
            raise NoExchangeRateAvailableError
        return row.rate

    async def convert(
        self, amount: Decimal, from_code: str, to_code: str
    ) -> Decimal | None:
        """
        Convert an amount between currencies using the latest rates.

        A rate missing from the db is fetched from the provider and stored.

        :param amount: amount in ``from_code``.
        :param from_code: currency ``amount`` is in.
        :param to_code: currency to convert into.
        :return: the converted amount rounded to cents, or ``None`` if a
            rate is unavailable both in the db and from the provider.
        """
        if from_code == to_code:
            return amount
        from_rate = await self._rate_or_fetch(from_code)
        to_rate = await self._rate_or_fetch(to_code)
        if not from_rate or to_rate is None:
            return None
        return (amount * to_rate / from_rate).quantize(Decimal("0.01"))

    async def _rate_or_fetch(self, currency_code: str) -> Decimal | None:
        if currency_code in self._rate_cache:
            return self._rate_cache[currency_code]
        try:
            rate: Decimal | None = await self.latest_rate(currency_code)
        except NoExchangeRateAvailableError:
            rate = await self._fetch_rate(currency_code)
        self._rate_cache[currency_code] = rate
        return rate

    async def _fetch_rate(self, currency_code: str) -> Decimal | None:
        try:
            quotes = await self._fetch_quotes()
        except ExchangeRateFetchError:
            return None
        _, rates = await self._store_quotes(quotes, date.today())
        self._rate_cache.update(rates)
        return rates.get(currency_code)

    async def _fetch_quotes(self) -> dict[str, float | str]:
        base = settings.exchange_rate_base_currency
        payload = await self._request(f"latest/{base}")
        return payload.get("conversion_rates", {})

    async def _request(self, path: str) -> dict[str, Any]:
        url = (
            f"{settings.exchange_rate_api_url}/{settings.exchange_rate_api_key}/{path}"
        )
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                response = await http.get(url)
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # "from None": the chained error's URL would leak the API key.
            raise ExchangeRateFetchError(type(exc).__name__) from None
        if payload.get("result") != "success":
            raise ExchangeRateFetchError(
                payload.get("error-type") or "Unknown provider error."
            )
        return payload

    async def _store_quotes(
        self, quotes: dict[str, float | str], as_of: date
    ) -> tuple[list[str], dict[str, Decimal]]:
        base = settings.exchange_rate_base_currency
        # Currency.code is 3 chars; skip anything malformed from the provider.
        rates = {
            code: Decimal(str(quote))
            for code, quote in quotes.items()
            if len(code) == 3 and code.isalpha() and code.isupper()
        }
        added = await self._add_missing_currencies([*rates, base])
        await self.rates.upsert_many_for_day(
            base, {code: rate for code, rate in rates.items() if code != base}, as_of
        )
        return added, rates

    async def _add_missing_currencies(self, codes: list[str]) -> list[str]:
        known = await self.currencies.list_codes()
        missing = sorted(set(codes) - known)
        if not missing:
            return []
        names = await self._fetch_currency_names()
        await self.currencies.add_missing(
            [{"code": code, "name": names.get(code, code)[:100]} for code in missing]
        )
        return missing

    async def _fetch_currency_names(self) -> dict[str, str]:
        try:
            payload = await self._request("codes")
        except ExchangeRateFetchError:
            return {}
        return dict(payload.get("supported_codes", []))
