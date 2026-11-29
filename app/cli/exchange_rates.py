"""Exchange-rate commands: ``refresh-exchange-rates``."""

from datetime import date, datetime

import click

from app.cli._async import run_async
from app.cli._db import cli_session
from app.config.settings import settings
from app.services.exchange_rate_service import (
    ExchangeRateFetchError,
    ExchangeRateService,
)


@click.command("refresh-exchange-rates")
@click.option(
    "--as-of",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    default=None,
    help="Date to store the rates under (YYYY-MM-DD); defaults to today.",
)
@run_async
async def refresh_exchange_rates(as_of: datetime | None) -> None:
    """Fetch rates for every active currency from the provider and store them."""
    today = as_of.date() if as_of is not None else date.today()
    async with cli_session() as session:
        service = ExchangeRateService(session)
        try:
            added = await service.refresh_rates(today=today)
        except ExchangeRateFetchError as exc:
            raise click.ClickException(
                f"Could not fetch exchange rates: {exc}"
            ) from exc

        stored = await service.rates.retrieve(
            base_currency=settings.exchange_rate_base_currency, as_of=today
        )
        if added:
            click.echo(f"Added {len(added)} new currencies: {', '.join(added)}.")
        click.echo(f"Stored {len(stored)} exchange rate(s) for {today}.")
