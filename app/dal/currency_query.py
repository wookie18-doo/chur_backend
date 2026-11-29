"""Router in front of the concrete currency DAO."""

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, select

from app.dal.sql.currency_dao import CurrencyDAO
from app.db.sql.models.currency import Currency


class CurrencyQuery(CurrencyDAO):
    """Everything the services need to read currency reference data."""

    async def list_active(self) -> list[Currency]:
        """
        Fetch the currencies currently offered for new accounts.

        :return: active currencies, ordered by code.
        """
        query = (
            select(Currency)
            .where(col(Currency.is_active).is_(True))
            .order_by(col(Currency.code))
        )
        result = await self.session.exec(query)
        return list(result.all())

    async def list_codes(self) -> set[str]:
        """
        Fetch the code of every currency, active or not.

        :return: currency codes.
        """
        result = await self.session.exec(select(Currency.code))
        return set(result.all())

    async def add_missing(self, rows: list[dict[str, str]]) -> None:
        """
        Insert currencies, silently skipping codes that already exist.

        :param rows: ``{"code": ..., "name": ...}`` dicts; inserted active.
        """
        if not rows:
            return
        query = (
            insert(Currency)
            .values([{**row, "is_active": True} for row in rows])
            .on_conflict_do_nothing(index_elements=["code"])
        )
        await self.session.exec(query)
