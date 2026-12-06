import uuid
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlmodel.ext.asyncio.session import AsyncSession

from app.dal.planned_spent_query import PlannedSpentQuery
from app.dal.wishlist_item_query import WishlistItemQuery
from app.db.sql.models.enums import PlanStatus, RecurrenceFrequency, Visibility
from app.db.sql.models.planned_spent import PlannedSpent
from app.db.sql.models.spent import Spent
from app.db.sql.models.users import User
from app.db.sql.models.wishlist import WishlistItem
from app.services.plan_repeat import check_repeat, next_window
from app.services.spent_service import SpentNotFoundError, SpentService
from app.services.visibility_service import VisibilityService
from app.services.wishlist_service import WishlistNotFoundError, WishlistService


class PlannedSpentNotFoundError(Exception):
    """Raised when a planned spent isn't visible/owned."""


class InvalidWishlistItemError(Exception):
    """Raised when attaching/detaching an item the actor may not edit."""


class InvalidSpentError(Exception):
    """Raised when attaching/detaching a spent the actor may not edit."""


class PlannedSpentService:
    """
    Business logic for planned spents (budget buckets).

    Flat, like ``PlannedIncomeService``. Many wishlist items and many
    spents attach to one planned spent through their own
    ``planned_spent_id``; attaching goes through the item/spent services.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.planned_spents = PlannedSpentQuery(session)
        self.items = WishlistItemQuery(session)
        self.wishlist_service = WishlistService(session)
        self.spent_service = SpentService(session)

    async def create(
        self,
        actor: User,
        name: str,
        category_id: int,
        amount: Decimal,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        frequency: RecurrenceFrequency | None = None,
        repeat_until: date | None = None,
        visibility: Visibility = Visibility.PRIVATE,
    ) -> PlannedSpent:
        """
        Create a planned spent owned by ``actor``.

        :param actor: the planned spent's owner.
        :param name: name.
        :param category_id: category to file it under.
        :param amount: budgeted amount.
        :param date_from: optional start of the window.
        :param date_to: optional end of the window.
        :param frequency: repeat period; realising rolls the window forward.
        :param repeat_until: last date a repeat may start on, if any.
        :param visibility: who besides ``actor`` may see it.
        :raises InvalidRepeatError: if ``frequency`` is set without ``date_from``.
        :return: the created planned spent.
        """
        anchor_day = check_repeat(frequency, date_from)
        return await self.planned_spents.create(
            user_id=actor.id,
            name=name,
            category_id=category_id,
            amount=amount,
            date_from=date_from,
            date_to=date_to,
            frequency=frequency,
            repeat_until=repeat_until,
            repeat_anchor_day=anchor_day,
            visibility=visibility,
        )

    async def _get_owned(
        self, actor: User, planned_spent_id: uuid.UUID
    ) -> PlannedSpent:
        planned_spent = await self.planned_spents.get(planned_spent_id)
        if planned_spent is None:
            raise PlannedSpentNotFoundError
        visibility_service = VisibilityService(actor.id, self.session)
        if not await visibility_service.can_edit(
            planned_spent.user_id, planned_spent.visibility
        ):
            raise PlannedSpentNotFoundError
        return planned_spent

    async def get_visible(
        self, actor: User, planned_spent_id: uuid.UUID
    ) -> PlannedSpent:
        """
        Fetch a planned spent ``actor`` is allowed to read.

        :param actor: user requesting the planned spent.
        :param planned_spent_id: planned spent to fetch.
        :raises PlannedSpentNotFoundError: if it doesn't exist or isn't
            visible to ``actor``.
        :return: the planned spent.
        """
        planned_spent = await self.planned_spents.get(planned_spent_id)
        if planned_spent is None:
            raise PlannedSpentNotFoundError
        visibility_service = VisibilityService(actor.id, self.session)
        if not await visibility_service.can_view(
            planned_spent.user_id, planned_spent.visibility
        ):
            raise PlannedSpentNotFoundError
        return planned_spent

    async def update(
        self, actor: User, planned_spent_id: uuid.UUID, **fields: object
    ) -> PlannedSpent:
        """
        Update fields on a planned spent owned by ``actor``.

        :param actor: user requesting the update.
        :param planned_spent_id: planned spent to update.
        :param fields: field values to set.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :raises InvalidRepeatError: if it would repeat without ``date_from``.
        :return: the updated planned spent.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        if fields.keys() & {"frequency", "date_from"}:
            fields["repeat_anchor_day"] = check_repeat(
                cast(
                    RecurrenceFrequency | None,
                    fields.get("frequency", planned_spent.frequency),
                ),
                cast(date | None, fields.get("date_from", planned_spent.date_from)),
            )
        return cast(
            PlannedSpent,
            await self.planned_spents.update(planned_spent_id, **fields),
        )

    async def delete(self, actor: User, planned_spent_id: uuid.UUID) -> None:
        """
        Delete a planned spent owned by ``actor``.

        :param actor: user requesting the deletion.
        :param planned_spent_id: planned spent to delete.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        """
        await self._get_owned(actor, planned_spent_id)
        await self.planned_spents.delete(planned_spent_id)

    async def list_planned_spents(
        self, actor: User, *, scope: str = "me"
    ) -> list[PlannedSpent]:
        """
        List planned spents visible to ``actor``.

        :param actor: user requesting the list.
        :param scope: ``"me"`` or ``"family"``.
        :return: matching planned spents.
        """
        visibility_service = VisibilityService(actor.id, self.session)
        owner_ids = await visibility_service.visible_owner_ids(scope=scope)
        return await self.planned_spents.list_visible(actor.id, owner_ids)

    async def realise(self, actor: User, planned_spent_id: uuid.UUID) -> PlannedSpent:
        """
        Close a planned spent, or roll its window forward if it repeats.

        :param actor: user requesting the realisation.
        :param planned_spent_id: planned spent being closed.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :return: the planned spent; a repeating one stays ``PLANNED`` and
            moves to its next window, unless ``repeat_until`` is passed.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        changes: dict[str, Any] = {"status": PlanStatus.REALISED}
        if planned_spent.frequency is not None and planned_spent.date_from is not None:
            start, end = next_window(
                planned_spent.frequency,
                planned_spent.repeat_anchor_day,
                planned_spent.date_from,
                planned_spent.date_to,
            )
            if (
                planned_spent.repeat_until is None
                or start <= planned_spent.repeat_until
            ):
                changes.update(status=PlanStatus.PLANNED, date_from=start, date_to=end)
        return cast(
            PlannedSpent,
            await self.planned_spents.update(planned_spent.id, **changes),
        )

    async def attach_wishlist_items(
        self, actor: User, planned_spent_id: uuid.UUID, item_ids: list[uuid.UUID]
    ) -> list[WishlistItem]:
        """
        Attach several wishlist items to one planned spent.

        An item attached elsewhere is moved to this planned spent.

        :param actor: user requesting the change.
        :param planned_spent_id: planned spent to attach to.
        :param item_ids: wishlist items to attach.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :raises InvalidWishlistItemError: if ``actor`` may not edit any of
            the items -- nothing is attached in that case.
        :return: every item now attached that ``actor`` can see.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        unique_ids = list(dict.fromkeys(item_ids))
        for item_id in unique_ids:
            try:
                await self.wishlist_service.get_editable_item(actor, item_id)
            except WishlistNotFoundError as exc:
                raise InvalidWishlistItemError from exc
        for item_id in unique_ids:
            await self.items.update(item_id, planned_spent_id=planned_spent.id)
        return await self.list_wishlist_items(actor, planned_spent.id)

    async def detach_wishlist_item(
        self, actor: User, planned_spent_id: uuid.UUID, item_id: uuid.UUID
    ) -> None:
        """
        Detach one wishlist item from a planned spent, keeping the item.

        :param actor: user requesting the change.
        :param planned_spent_id: planned spent the item is attached to.
        :param item_id: item to detach.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :raises InvalidWishlistItemError: if the item isn't attached to the
            planned spent or ``actor`` may not edit it.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        try:
            item = await self.wishlist_service.get_editable_item(actor, item_id)
        except WishlistNotFoundError as exc:
            raise InvalidWishlistItemError from exc
        if item.planned_spent_id != planned_spent.id:
            raise InvalidWishlistItemError
        await self.items.update(item.id, planned_spent_id=None)

    async def list_wishlist_items(
        self, actor: User, planned_spent_id: uuid.UUID
    ) -> list[WishlistItem]:
        """
        List the wishlist items attached to a planned spent.

        :param actor: user requesting the list.
        :param planned_spent_id: planned spent to list items for.
        :raises PlannedSpentNotFoundError: if it isn't visible to ``actor``.
        :return: attached items ``actor`` may see.
        """
        planned_spent = await self.get_visible(actor, planned_spent_id)
        return await self.items.list_for_planned_spents(actor.id, {planned_spent.id})

    async def attach_spents(
        self, actor: User, planned_spent_id: uuid.UUID, spent_ids: list[uuid.UUID]
    ) -> list[Spent]:
        """
        Attach several spents to one planned spent.

        A spent attached elsewhere is moved to this planned spent.

        :param actor: user requesting the change.
        :param planned_spent_id: planned spent to attach to.
        :param spent_ids: spents to attach.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :raises InvalidSpentError: if ``actor`` may not edit any of the
            spents -- nothing is attached in that case.
        :return: every spent now attached that ``actor`` can see.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        unique_ids = list(dict.fromkeys(spent_ids))
        for spent_id in unique_ids:
            try:
                await self.spent_service.get_editable(actor, spent_id)
            except SpentNotFoundError as exc:
                raise InvalidSpentError from exc
        for spent_id in unique_ids:
            await self.spent_service.update(
                actor, spent_id, planned_spent_id=planned_spent.id
            )
        return await self.spent_service.list_for_planned_spent(actor, planned_spent.id)

    async def detach_spent(
        self, actor: User, planned_spent_id: uuid.UUID, spent_id: uuid.UUID
    ) -> None:
        """
        Detach one spent from a planned spent, keeping the spent.

        :param actor: user requesting the change.
        :param planned_spent_id: planned spent the spent is attached to.
        :param spent_id: spent to detach.
        :raises PlannedSpentNotFoundError: if it isn't owned by ``actor``.
        :raises InvalidSpentError: if the spent isn't attached to the
            planned spent or ``actor`` may not edit it.
        """
        planned_spent = await self._get_owned(actor, planned_spent_id)
        try:
            spent = await self.spent_service.get_editable(actor, spent_id)
        except SpentNotFoundError as exc:
            raise InvalidSpentError from exc
        if spent.planned_spent_id != planned_spent.id:
            raise InvalidSpentError
        await self.spent_service.update(actor, spent_id, planned_spent_id=None)

    async def list_spents(
        self, actor: User, planned_spent_id: uuid.UUID
    ) -> list[Spent]:
        """
        List the spents attached to a planned spent.

        :param actor: user requesting the list.
        :param planned_spent_id: planned spent to list spents for.
        :raises PlannedSpentNotFoundError: if it isn't visible to ``actor``.
        :return: attached spents ``actor`` may see, most recent first.
        """
        planned_spent = await self.get_visible(actor, planned_spent_id)
        return await self.spent_service.list_for_planned_spent(actor, planned_spent.id)
