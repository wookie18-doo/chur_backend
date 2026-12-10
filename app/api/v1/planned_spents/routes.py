import uuid
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.base.base import RequestUser
from app.api.dependencies.auth import require_auth
from app.api.dependencies.planned_spents import get_planned_spent_service
from app.api.dependencies.row_currency import get_row_currency_service
from app.api.v1.planned_spents.schema import (
    PlannedSpentCreate,
    PlannedSpentItemsAttach,
    PlannedSpentRead,
    PlannedSpentSpentsAttach,
    PlannedSpentUpdate,
)
from app.api.v1.profile_amounts import with_profile_amounts
from app.api.v1.spents.schema import SpentRead
from app.api.v1.wishlists.schema import WishlistItemRead
from app.db.sql.models.planned_spent import PlannedSpent
from app.db.sql.models.users import User
from app.db.sql.models.wishlist import WishlistItem
from app.services.plan_repeat import InvalidRepeatError, repeat_fields
from app.services.planned_spent_service import (
    InvalidSpentError,
    InvalidWishlistItemError,
    PlannedSpentNotFoundError,
    PlannedSpentService,
)
from app.services.row_currency_service import RowCurrencyService

router = APIRouter(prefix="/planned-spents", tags=["planned-spents"])

_NOT_FOUND = "Planned spent not found."
_REPEAT_DETAIL = "repeat needs a weekly, monthly or yearly frequency and a date."


@router.get("", response_model=list[PlannedSpentRead])
async def list_planned_spents(
    scope: str = Query("me", pattern="^(me|family)$"),
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> list[PlannedSpent]:
    """
    List planned spents visible to the current user.

    :param scope: ``"me"`` or ``"family"``.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :return: matching planned spents.
    """
    return await planned_spent_service.list_planned_spents(
        cast(User, user.unwrap()), scope=scope
    )


@router.post("", response_model=PlannedSpentRead, status_code=status.HTTP_201_CREATED)
async def create_planned_spent(
    payload: PlannedSpentCreate,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> PlannedSpent:
    """
    Create a planned spent owned by the current user.

    :param payload: planned-spent creation payload.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 400, if the repeat settings are invalid.
    :return: the created planned spent.
    """
    try:
        return await planned_spent_service.create(
            cast(User, user.unwrap()),
            payload.name,
            payload.category_id,
            payload.amount,
            date_from=payload.date_from,
            date_to=payload.date_to,
            frequency=payload.frequency,
            repeat_until=payload.repeat_until,
            visibility=payload.visibility,
        )
    except InvalidRepeatError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_REPEAT_DETAIL
        ) from exc


@router.get("/{planned_spent_id}", response_model=PlannedSpentRead)
async def read_planned_spent(
    planned_spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> PlannedSpent:
    """
    Fetch a planned spent the current user is allowed to read.

    :param planned_spent_id: planned spent to fetch.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404, if it doesn't exist or isn't visible.
    :return: the planned spent.
    """
    try:
        return await planned_spent_service.get_visible(
            cast(User, user.unwrap()), planned_spent_id
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc


@router.patch("/{planned_spent_id}", response_model=PlannedSpentRead)
async def update_planned_spent(
    planned_spent_id: uuid.UUID,
    payload: PlannedSpentUpdate,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> PlannedSpent:
    """
    Update fields on a planned spent owned by the current user.

    :param planned_spent_id: planned spent to update.
    :param payload: fields to change; omitted fields are left as-is.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404, if it isn't owned by the user; 400, on
        invalid repeat settings.
    :return: the updated planned spent.
    """
    try:
        return await planned_spent_service.update(
            cast(User, user.unwrap()),
            planned_spent_id,
            **repeat_fields(payload.model_dump(exclude_unset=True)),
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    except InvalidRepeatError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_REPEAT_DETAIL
        ) from exc


@router.delete("/{planned_spent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_planned_spent(
    planned_spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> None:
    """
    Delete a planned spent owned by the current user.

    :param planned_spent_id: planned spent to delete.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404, if it isn't owned by the user.
    """
    try:
        await planned_spent_service.delete(cast(User, user.unwrap()), planned_spent_id)
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc


@router.post("/{planned_spent_id}/realise", response_model=PlannedSpentRead)
async def realise_planned_spent(
    planned_spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> PlannedSpent:
    """
    Close a planned spent, or roll its window forward if it repeats.

    :param planned_spent_id: planned spent being closed.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404, if it isn't owned by the user.
    :return: the planned spent.
    """
    try:
        return await planned_spent_service.realise(
            cast(User, user.unwrap()), planned_spent_id
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc


@router.get("/{planned_spent_id}/wishlist-items", response_model=list[WishlistItemRead])
async def list_planned_spent_wishlist_items(
    planned_spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> list[WishlistItem]:
    """
    List the wishlist items attached to a planned spent.

    :param planned_spent_id: planned spent to list items for.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404, if it isn't visible.
    :return: attached items the user may see.
    """
    try:
        return await planned_spent_service.list_wishlist_items(
            cast(User, user.unwrap()), planned_spent_id
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc


@router.post(
    "/{planned_spent_id}/wishlist-items", response_model=list[WishlistItemRead]
)
async def attach_planned_spent_wishlist_items(
    planned_spent_id: uuid.UUID,
    payload: PlannedSpentItemsAttach,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> list[WishlistItem]:
    """
    Attach several wishlist items to one planned spent.

    :param planned_spent_id: planned spent to attach to.
    :param payload: ids of the items to attach.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404/400, see the service's own errors.
    :return: every item now attached.
    """
    try:
        return await planned_spent_service.attach_wishlist_items(
            cast(User, user.unwrap()), planned_spent_id, payload.item_ids
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    except InvalidWishlistItemError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="item_ids must only name wishlist items you may edit.",
        ) from exc


@router.delete(
    "/{planned_spent_id}/wishlist-items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def detach_planned_spent_wishlist_item(
    planned_spent_id: uuid.UUID,
    item_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> None:
    """
    Detach one wishlist item from a planned spent, keeping the item.

    :param planned_spent_id: planned spent the item is attached to.
    :param item_id: item to detach.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404/400, see the service's own errors.
    """
    try:
        await planned_spent_service.detach_wishlist_item(
            cast(User, user.unwrap()), planned_spent_id, item_id
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    except InvalidWishlistItemError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="item_id must name an item attached to this planned spent.",
        ) from exc


@router.get("/{planned_spent_id}/spents", response_model=list[SpentRead])
async def list_planned_spent_spents(
    planned_spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
    currency_service: RowCurrencyService = Depends(get_row_currency_service),
) -> list[SpentRead]:
    """
    List the spents attached to a planned spent.

    :param planned_spent_id: planned spent to list spents for.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :param currency_service: converts amounts into the user's currency.
    :raises HTTPException: 404, if it isn't visible.
    :return: attached spents the user may see, most recent first.
    """
    actor = cast(User, user.unwrap())
    try:
        spents = await planned_spent_service.list_spents(actor, planned_spent_id)
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    return await with_profile_amounts(currency_service, actor, spents, SpentRead)


@router.post("/{planned_spent_id}/spents", response_model=list[SpentRead])
async def attach_planned_spent_spents(
    planned_spent_id: uuid.UUID,
    payload: PlannedSpentSpentsAttach,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
    currency_service: RowCurrencyService = Depends(get_row_currency_service),
) -> list[SpentRead]:
    """
    Attach several existing spents to one planned spent.

    :param planned_spent_id: planned spent to attach to.
    :param payload: ids of the spents to attach.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :param currency_service: converts amounts into the user's currency.
    :raises HTTPException: 404/400, see the service's own errors.
    :return: every spent now attached.
    """
    actor = cast(User, user.unwrap())
    try:
        spents = await planned_spent_service.attach_spents(
            actor, planned_spent_id, payload.spent_ids
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    except InvalidSpentError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="spent_ids must only name spents you may edit.",
        ) from exc
    return await with_profile_amounts(currency_service, actor, spents, SpentRead)


@router.delete(
    "/{planned_spent_id}/spents/{spent_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def detach_planned_spent_spent(
    planned_spent_id: uuid.UUID,
    spent_id: uuid.UUID,
    user: RequestUser = Depends(require_auth),
    planned_spent_service: PlannedSpentService = Depends(get_planned_spent_service),
) -> None:
    """
    Detach one spent from a planned spent, keeping the spent itself.

    :param planned_spent_id: planned spent the spent is attached to.
    :param spent_id: spent to detach.
    :param user: the authenticated user.
    :param planned_spent_service: planned spent service.
    :raises HTTPException: 404/400, see the service's own errors.
    """
    try:
        await planned_spent_service.detach_spent(
            cast(User, user.unwrap()), planned_spent_id, spent_id
        )
    except PlannedSpentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        ) from exc
    except InvalidSpentError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="spent_id must name a spent attached to this planned spent.",
        ) from exc
