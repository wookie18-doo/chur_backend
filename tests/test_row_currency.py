from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette import status

from app.config.settings import settings
from app.dal.exchange_rate_query import ExchangeRateQuery

_REAL_CLIENT = httpx.AsyncClient


async def _register_and_login(client: AsyncClient, email: str) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct horse battery staple"},
    )
    await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct horse battery staple"},
    )


async def _seed_rates(dbsession: AsyncSession) -> None:
    # Per 1 USD: EUR 0.5, GBP 0.25 -> 1 GBP == 2 EUR.
    rates = ExchangeRateQuery(dbsession)
    base = settings.exchange_rate_base_currency
    for code, rate in (("EUR", "0.5"), ("GBP", "0.25")):
        await rates.upsert_for_day(code, base, Decimal(rate), date.today())


def _block_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": "error", "error-type": "down"})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )


async def _account(client: AsyncClient, currency: str = "EUR") -> str:
    response = await client.post(
        "/api/v1/accounts",
        json={"name": f"Acc {currency}", "kind": "bank", "currency": currency},
    )
    account_id: str = response.json()["id"]
    return account_id


async def _category(client: AsyncClient, kind: str) -> int:
    response = await client.get("/api/v1/categories", params={"kind": kind})
    category_id: int = response.json()[0]["id"]
    return category_id


async def _spent(client: AsyncClient, account_id: str, **extra: Any) -> Any:
    return await client.post(
        "/api/v1/spents",
        json={
            "account_id": account_id,
            "category_id": await _category(client, "expense"),
            "amount": "100.00",
            "spent_at": "2026-12-01",
            **extra,
        },
    )


async def test_spent_without_currency_uses_account_currency(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Omitting currency keeps the amount and labels it with the account's."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc1@example.com")
    account_id = await _account(client, "EUR")

    response = await _spent(client, account_id)

    body = response.json()
    assert response.status_code == status.HTTP_201_CREATED
    assert (Decimal(body["amount"]), body["currency"]) == (Decimal(100), "EUR")
    assert Decimal(body["profile_currency_amount"]) == Decimal(100)


async def test_spent_in_other_currency_is_converted_to_account_currency(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """200 GBP on a EUR account is stored as 400 EUR."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc2@example.com")
    account_id = await _account(client, "EUR")

    response = await _spent(client, account_id, amount="200.00", currency="GBP")

    body = response.json()
    assert response.status_code == status.HTTP_201_CREATED
    assert (Decimal(body["amount"]), body["currency"]) == (Decimal(400), "EUR")


async def test_spent_with_unsupported_currency_is_rejected(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """An unknown currency code is a 400."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc3@example.com")
    account_id = await _account(client, "EUR")

    response = await _spent(client, account_id, currency="XYZ")

    assert response.status_code == status.HTTP_400_BAD_REQUEST


async def test_spent_without_rate_is_rejected_and_not_saved(
    client: AsyncClient, dbsession: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No rate for the conversion: 400 and nothing stored."""
    _block_provider(monkeypatch)
    await _register_and_login(client, "rc4@example.com")
    account_id = await _account(client, "EUR")

    response = await _spent(client, account_id, currency="CHF")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert (await client.get("/api/v1/spents")).json() == []


async def test_profile_currency_amount_follows_viewer_currency(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """100 EUR is shown as 50 GBP to a GBP profile, amount untouched."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc5@example.com")
    account_id = await _account(client, "EUR")
    created = (await _spent(client, account_id)).json()
    await client.patch("/api/v1/users/me/settings", json={"currency": "GBP"})

    listed = (await client.get("/api/v1/spents")).json()[0]
    detail = (await client.get(f"/api/v1/spents/{created['id']}")).json()

    for body in (listed, detail):
        assert Decimal(body["amount"]) == Decimal(100)
        assert body["currency"] == "EUR"
        assert Decimal(body["profile_currency_amount"]) == Decimal(50)


async def test_update_currency_without_amount_is_rejected(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Changing only the currency would silently relabel the amount."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc6@example.com")
    spent = (await _spent(client, await _account(client, "EUR"))).json()

    response = await client.patch(
        f"/api/v1/spents/{spent['id']}", json={"currency": "GBP"}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


async def test_update_amount_with_currency_converts(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Editing with amount+currency converts into the account currency."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc7@example.com")
    spent = (await _spent(client, await _account(client, "EUR"))).json()

    response = await client.patch(
        f"/api/v1/spents/{spent['id']}", json={"amount": "10.00", "currency": "GBP"}
    )

    body = response.json()
    assert (Decimal(body["amount"]), body["currency"]) == (Decimal(20), "EUR")


async def test_income_currency_conversion_and_profile_amount(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Incomes follow the same currency rules as spents."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc8@example.com")
    account_id = await _account(client, "EUR")
    await client.patch("/api/v1/users/me/settings", json={"currency": "GBP"})

    response = await client.post(
        "/api/v1/incomes",
        json={
            "account_id": account_id,
            "category_id": await _category(client, "income"),
            "amount": "50.00",
            "currency": "GBP",
            "received_at": "2026-12-01",
        },
    )

    body = response.json()
    assert response.status_code == status.HTTP_201_CREATED
    assert (Decimal(body["amount"]), body["currency"]) == (Decimal(100), "EUR")
    assert Decimal(body["profile_currency_amount"]) == Decimal(50)
    listed = (await client.get("/api/v1/incomes")).json()[0]
    assert Decimal(listed["profile_currency_amount"]) == Decimal(50)


async def test_completed_analytic_totals_use_profile_currency(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Category/grand totals are converted; each spent carries its own value."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc9@example.com")
    await _spent(client, await _account(client, "EUR"))
    await client.patch("/api/v1/users/me/settings", json={"currency": "GBP"})

    response = await client.get(
        "/api/v1/analytic/category/wishlist/completed",
        params={"date_from": "2026-12-01", "date_to": "2026-12-31"},
    )

    body = response.json()
    assert Decimal(body["total"]) == Decimal(50)
    spent = body["categories"][0]["spents"][0]
    assert Decimal(spent["profile_currency_amount"]) == Decimal(50)
    assert Decimal(spent["amount"]) == Decimal(100)


async def test_report_totals_use_profile_currency(
    client: AsyncClient, dbsession: AsyncSession
) -> None:
    """Mixed-currency rows are converted before they are summed."""
    await _seed_rates(dbsession)
    await _register_and_login(client, "rc10@example.com")
    await _spent(client, await _account(client, "EUR"))
    await _spent(client, await _account(client, "GBP"))
    await client.patch("/api/v1/users/me/settings", json={"currency": "GBP"})

    response = await client.get(
        "/api/v1/reports/summary",
        params={"date_from": "2026-12-01", "date_to": "2026-12-31"},
    )

    body = response.json()
    assert body["currency"] == "GBP"
    assert Decimal(body["total_spent"]) == Decimal(150)
