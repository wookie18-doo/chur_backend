"""
Router in front of the concrete wishlist-item DAO.

``WishlistItemQuery`` inherits directly from the concrete
``WishlistItemDAO`` for whichever backend was chosen, so every generic
``create``/``get``/``retrieve``/``update``/``delete`` operation is
already available on it as an inherited method, and it only adds the
domain-specific lookups ``WishlistService`` needs on top of them.
"""

import uuid
from datetime import date

from sqlmodel import and_, case, col, func, or_, select

from app.dal.sql.wishlist_item_dao import WishlistItemDAO
from app.db.sql.models.enums import Visibility
from app.db.sql.models.wishlist import Wishlist, WishlistItem


class WishlistItemQuery(WishlistItemDAO):
    """Everything ``WishlistService`` needs to read and write wishlist items."""

    async def list_by_wishlist(self, wishlist_id: uuid.UUID) -> list[WishlistItem]:
        """
        Fetch every item on a wishlist.

        :param wishlist_id: parent wishlist.
        :return: its items.
        """
        return await self.retrieve(wishlist_id=wishlist_id)

    async def list_for_range(
        self,
        requester_id: uuid.UUID,
        owner_ids: set[uuid.UUID],
        *,
        date_from: date,
        date_to: date,
    ) -> list[WishlistItem]:
        """
        Fetch wishlist items planned within a date range.

        An item's window is its own ``planned_date``..``planned_date_to``,
        or its wishlist's ``date_from``..``date_to`` when the item has no
        date; it matches when that window overlaps the range. Items with
        no date anywhere never match. Visibility mirrors
        ``WishlistService.list_items``: the wishlist owner sees every
        item, anyone else needs both the wishlist and the item's
        effective visibility to be ``Visibility.FAMILY``.

        :param requester_id: user asking for the list.
        :param owner_ids: wishlist owners in scope.
        :param date_from: earliest date of the range, inclusive.
        :param date_to: latest date of the range, inclusive.
        :return: matching items, earliest window first.
        """
        window_start = func.coalesce(
            WishlistItem.planned_date, Wishlist.date_from, Wishlist.date_to
        )
        window_end = case(
            (
                col(WishlistItem.planned_date).is_not(None),
                func.coalesce(WishlistItem.planned_date_to, WishlistItem.planned_date),
            ),
            else_=func.coalesce(Wishlist.date_to, Wishlist.date_from),
        )
        effective = func.coalesce(WishlistItem.visibility, Wishlist.visibility)
        query = (
            select(WishlistItem)
            .join(Wishlist, col(Wishlist.id) == col(WishlistItem.wishlist_id))
            .where(col(Wishlist.user_id).in_(owner_ids))
            .where(
                or_(
                    Wishlist.user_id == requester_id,
                    and_(
                        Wishlist.visibility == Visibility.FAMILY,
                        effective == Visibility.FAMILY,
                    ),
                )
            )
            .where(window_start <= date_to)
            .where(window_end >= date_from)
            .order_by(window_start, col(WishlistItem.name))
        )
        result = await self.session.exec(query)
        return list(result.all())

    async def list_by_planned_spent(
        self, planned_spent_id: uuid.UUID
    ) -> list[WishlistItem]:
        """
        Fetch every wishlist item attached to one planned spent, any owner.

        :param planned_spent_id: planned spent to look up.
        :return: its attached items, by name.
        """
        query = (
            select(WishlistItem)
            .where(WishlistItem.planned_spent_id == planned_spent_id)
            .order_by(col(WishlistItem.name))
        )
        result = await self.session.exec(query)
        return list(result.all())

    async def list_for_planned_spents(
        self, requester_id: uuid.UUID, planned_spent_ids: set[uuid.UUID]
    ) -> list[WishlistItem]:
        """
        Fetch items attached to any of ``planned_spent_ids``, visibly.

        The wishlist owner sees every item, anyone else needs both the
        wishlist and the item's effective visibility to be
        ``Visibility.FAMILY`` -- same rule as :meth:`list_for_range`.

        :param requester_id: user asking for the items.
        :param planned_spent_ids: planned spents whose items are wanted.
        :return: matching items, by name.
        """
        effective = func.coalesce(WishlistItem.visibility, Wishlist.visibility)
        query = (
            select(WishlistItem)
            .join(Wishlist, col(Wishlist.id) == col(WishlistItem.wishlist_id))
            .where(col(WishlistItem.planned_spent_id).in_(planned_spent_ids))
            .where(
                or_(
                    Wishlist.user_id == requester_id,
                    and_(
                        Wishlist.visibility == Visibility.FAMILY,
                        effective == Visibility.FAMILY,
                    ),
                )
            )
            .order_by(col(WishlistItem.name))
        )
        result = await self.session.exec(query)
        return list(result.all())
