from collections.abc import Sequence

from pydantic import BaseModel

from app.db.sql.models.users import User
from app.services.row_currency_service import CurrencyRow, RowCurrencyService


async def with_profile_amounts[ReadT: BaseModel](
    currency_service: RowCurrencyService,
    actor: User,
    rows: Sequence[CurrencyRow],
    read_cls: type[ReadT],
) -> list[ReadT]:
    """
    Build read models for rows and fill their ``profile_currency_amount``.

    :param currency_service: converts amounts into the viewer's currency.
    :param actor: the viewer.
    :param rows: spents/incomes to serialise.
    :param read_cls: read schema with a ``profile_currency_amount`` field.
    :return: one read model per row, in order.
    """
    amounts = await currency_service.profile_amounts(actor, rows)
    return [
        read_cls.model_validate(row).model_copy(
            update={"profile_currency_amount": amounts[row.id]}
        )
        for row in rows
    ]
