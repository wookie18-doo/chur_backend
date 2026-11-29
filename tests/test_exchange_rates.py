from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from app.config.settings import settings
from app.services.exchange_rate_service import (
    ExchangeRateFetchError,
    ExchangeRateService,
    NoExchangeRateAvailableError,
)

_REAL_CLIENT = httpx.AsyncClient


def _mock_provider(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    return seen


async def test_refresh_rates_stores_and_upserts(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful payload stores a row per active currency, once per day."""
    seen = _mock_provider(
        monkeypatch,
        {
            "result": "success",
            "conversion_rates": {"USD": 1, "EUR": 0.9, "GBP": 0.75, "CHF": 0.88},
        },
    )
    service = ExchangeRateService(dbsession)
    today = date(2026, 10, 11)

    await service.refresh_rates(today=today)
    _mock_provider(
        monkeypatch, {"result": "success", "conversion_rates": {"EUR": 0.95}}
    )
    await service.refresh_rates(today=today)

    assert seen[0].url.path.endswith(f"/latest/{settings.exchange_rate_base_currency}")
    assert await service.rates.retrieve(currency_code="USD") == []
    assert await service.latest_rate("EUR") == Decimal("0.95")
    assert await service.latest_rate("GBP") == Decimal("0.75")
    assert len(await service.rates.retrieve(currency_code="EUR")) == 1


async def test_refresh_rates_raises_on_provider_error(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A {success: false} payload surfaces instead of being swallowed."""
    _mock_provider(
        monkeypatch,
        {"result": "error", "error-type": "invalid-key"},
    )

    with pytest.raises(ExchangeRateFetchError, match="invalid-key"):
        await ExchangeRateService(dbsession).refresh_rates()


async def test_latest_rate_for_base_is_one_without_db(
    dbsession: AsyncSession,
) -> None:
    """The base currency is definitionally 1; unknown currencies raise."""
    service = ExchangeRateService(dbsession)

    assert await service.latest_rate(settings.exchange_rate_base_currency) == 1
    with pytest.raises(NoExchangeRateAvailableError):
        await service.latest_rate("CHF")


async def test_convert_uses_stored_rates(dbsession: AsyncSession) -> None:
    """Conversion crosses through the base currency using db rates."""
    service = ExchangeRateService(dbsession)
    base = settings.exchange_rate_base_currency
    await service.rates.upsert_for_day("EUR", base, Decimal("0.5"), date.today())
    await service.rates.upsert_for_day("GBP", base, Decimal("0.25"), date.today())

    assert await service.convert(Decimal(100), "EUR", "GBP") == Decimal("50.00")
    assert await service.convert(Decimal(100), "EUR", "EUR") == Decimal(100)


async def test_convert_fetches_and_stores_missing_rate(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rate missing from the db is fetched from the provider and kept."""
    base = settings.exchange_rate_base_currency
    seen = _mock_provider(
        monkeypatch, {"result": "success", "conversion_rates": {base: 1, "CHF": 0.8}}
    )
    service = ExchangeRateService(dbsession)

    converted = await service.convert(Decimal(10), base, "CHF")

    assert converted == Decimal("8.00")
    assert len(seen) == 1
    assert await service.latest_rate("CHF") == Decimal("0.8")


async def test_convert_returns_none_without_rate(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No db rate and a failed provider call yields None, not an error."""
    _mock_provider(monkeypatch, {"result": "error", "error-type": "quota-reached"})

    service = ExchangeRateService(dbsession)

    base = settings.exchange_rate_base_currency
    assert await service.convert(Decimal(10), base, "CHF") is None


async def test_network_error_does_not_leak_api_key(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The key sits in the URL path, so transport errors must hide the URL."""
    monkeypatch.setattr(settings, "exchange_rate_api_key", "secret-key-123")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )

    with pytest.raises(ExchangeRateFetchError) as info:
        await ExchangeRateService(dbsession).refresh_rates()

    assert "secret-key-123" not in str(info.value)
    assert info.value.__cause__ is None


def _mock_routes(
    monkeypatch: pytest.MonkeyPatch, payloads: dict[str, dict[str, Any]]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        for suffix, payload in payloads.items():
            if request.url.path.endswith(suffix):
                return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"result": "error", "error-type": "nope"})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    return seen


async def test_refresh_rates_adds_missing_currencies_once(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unknown provider currencies are added once, named via /codes."""
    base = settings.exchange_rate_base_currency
    seen = _mock_routes(
        monkeypatch,
        {
            f"/latest/{base}": {
                "result": "success",
                "conversion_rates": {base: 1, "EUR": 0.9, "JPY": 150.5, "AED": 3.67},
            },
            "/codes": {
                "result": "success",
                "supported_codes": [["JPY", "Japanese Yen"], ["AED", "UAE Dirham"]],
            },
        },
    )
    service = ExchangeRateService(dbsession)

    added = await service.refresh_rates(today=date(2026, 10, 12))
    added_again = await service.refresh_rates(today=date(2026, 10, 12))

    assert added == ["AED", "JPY"]
    assert added_again == []
    assert sum(r.url.path.endswith("/codes") for r in seen) == 1
    jpy = await service.currencies.retrieve(code="JPY")
    assert [(c.name, c.is_active) for c in jpy] == [("Japanese Yen", True)]
    assert await service.latest_rate("JPY") == Decimal("150.5")
    assert len(await service.rates.retrieve(currency_code="JPY")) == 1


async def test_new_currency_falls_back_to_code_as_name(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If /codes fails the new currency is still added, named by its code."""
    base = settings.exchange_rate_base_currency
    _mock_routes(
        monkeypatch,
        {
            f"/latest/{base}": {
                "result": "success",
                "conversion_rates": {base: 1, "SEK": 10.4},
            }
        },
    )
    service = ExchangeRateService(dbsession)

    await service.refresh_rates()

    sek = await service.currencies.retrieve(code="SEK")
    assert [c.name for c in sek] == ["SEK"]


async def test_on_demand_fetch_stores_every_rate(
    dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A conversion's provider call stores all quoted rates, not just one."""
    base = settings.exchange_rate_base_currency
    seen = _mock_routes(
        monkeypatch,
        {
            f"/latest/{base}": {
                "result": "success",
                "conversion_rates": {base: 1, "CHF": 0.8, "NOK": 10.0},
            }
        },
    )
    service = ExchangeRateService(dbsession)

    assert await service.convert(Decimal(10), base, "CHF") == Decimal("8.00")
    assert await service.convert(Decimal(10), base, "NOK") == Decimal("100.00")

    latest_calls = [r for r in seen if "/latest/" in r.url.path]
    assert len(latest_calls) == 1
    assert await service.rates.latest("NOK", base) is not None
