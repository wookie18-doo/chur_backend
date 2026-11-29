"""
Tests for the ``refresh-exchange-rates`` admin CLI command.

The command commits through its own engine, so each test deletes the
rows it stored instead of relying on a rollback.
"""

import asyncio
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest
from click.testing import CliRunner
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col

from app.cli._db import cli_session
from app.cli.main import cli
from app.config.settings import settings
from app.dal.exchange_rate_query import ExchangeRateQuery
from app.db.sql.models.currency import ExchangeRate

_REAL_CLIENT = httpx.AsyncClient
_AS_OF = date(2001, 1, 1)


def _mock_provider(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )


async def _delete_rates() -> None:
    async with cli_session() as session:
        await session.exec(
            delete(ExchangeRate).where(col(ExchangeRate.as_of) == _AS_OF)
        )


async def test_refresh_exchange_rates_cli_stores_rates(
    _engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command stores each quoted rate under the given date."""
    base = settings.exchange_rate_base_currency
    _mock_provider(
        monkeypatch,
        {"result": "success", "conversion_rates": {base: 1, "EUR": 0.9, "GBP": 0.75}},
    )

    try:
        result = await asyncio.to_thread(
            CliRunner().invoke,
            cli,
            ["refresh-exchange-rates", "--as-of", _AS_OF.isoformat()],
        )
        assert result.exit_code == 0, result.output
        assert "Stored 2 exchange rate(s) for 2001-01-01." in result.output

        async with cli_session() as session:
            rows = await ExchangeRateQuery(session).retrieve(as_of=_AS_OF)
            rates = {r.currency_code: r.rate for r in rows}
        assert rates == {"EUR": Decimal("0.9"), "GBP": Decimal("0.75")}
    finally:
        await _delete_rates()


async def test_refresh_exchange_rates_cli_reports_provider_error(
    _engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider failure exits non-zero with its message, not a traceback."""
    _mock_provider(monkeypatch, {"result": "error", "error-type": "invalid-key"})

    result = await asyncio.to_thread(
        CliRunner().invoke,
        cli,
        ["refresh-exchange-rates", "--as-of", _AS_OF.isoformat()],
    )

    assert result.exit_code == 1
    assert "invalid-key" in result.output
