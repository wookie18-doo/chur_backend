"""
Router in front of the concrete planned-spent DAO.

``PlannedSpentQuery`` inherits directly from the concrete
``PlannedSpentDAO`` for whichever backend was chosen, so every generic
``create``/``get``/``retrieve``/``update``/``delete`` operation is
already available on it as an inherited method, and it only adds the
domain-specific lookups ``PlannedSpentService`` needs on top of them.
"""

import uuid
from datetime import date

from sqlmodel import and_, col, func, or_, select

from app.dal.sql.planned_spent_dao import PlannedSpentDAO
from app.db.sql.models.enums import Visibility
from app.db.sql.models.planned_spent import PlannedSpent


class PlannedSpentQuery(PlannedSpentDAO):
    """Everything ``PlannedSpentService`` needs to read/write planned spents."""

    async def list_visible(
        self, requester_id: uuid.UUID, owner_ids: set[uuid.UUID]
    ) -> list[PlannedSpent]:
        """
        Fetch planned spents visible to ``requester_id`` among ``owner_ids``.

        Same visibility rule as ``SpentQuery.list_for_range``.

        :param requester_id: user asking for the list.
        :param owner_ids: owners whose planned spents are in scope.
        :return: matching planned spents.
        """
        query = (
            select(PlannedSpent)
            .where(col(PlannedSpent.user_id).in_(owner_ids))
            .where(
                or_(
                    PlannedSpent.user_id == requester_id,
                    PlannedSpent.visibility == Visibility.FAMILY,
                )
            )
        )
        result = await self.session.exec(query)
        return list(result.all())

    async def list_for_analytic(
        self,
        requester_id: uuid.UUID,
        owner_ids: set[uuid.UUID],
        *,
        date_from: date,
        date_to: date,
        include_ids: set[uuid.UUID],
    ) -> list[PlannedSpent]:
        """
        Fetch visible planned spents relevant to a date range.

        A plan matches when its window (``date_from``..``date_to``, either
        end standing in for a missing one) overlaps the range, or its id
        is in ``include_ids``. Undated plans match only via ``include_ids``.
        Visibility is the same rule as :meth:`list_visible`.

        :param requester_id: user asking for the list.
        :param owner_ids: owners whose planned spents are in scope.
        :param date_from: earliest date of the range, inclusive.
        :param date_to: latest date of the range, inclusive.
        :param include_ids: plans to include whatever their window.
        :return: matching planned spents, by name.
        """
        window_start = func.coalesce(PlannedSpent.date_from, PlannedSpent.date_to)
        window_end = func.coalesce(PlannedSpent.date_to, PlannedSpent.date_from)
        query = (
            select(PlannedSpent)
            .where(col(PlannedSpent.user_id).in_(owner_ids))
            .where(
                or_(
                    PlannedSpent.user_id == requester_id,
                    PlannedSpent.visibility == Visibility.FAMILY,
                )
            )
            .where(
                or_(
                    and_(window_start <= date_to, window_end >= date_from),
                    col(PlannedSpent.id).in_(include_ids),
                )
            )
            .order_by(col(PlannedSpent.name))
        )
        result = await self.session.exec(query)
        return list(result.all())
