from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette import status

from tests.test_analytic import _category_ids, _create_account, _register_and_login

BASE = "/api/v1/planned-spents"


def _second_client(fastapi_app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(fastapi_app), base_url="http://test", timeout=2.0
    )


async def _create_plan(client: AsyncClient, **extra: object) -> dict[str, Any]:
    category_id = (await _category_ids(client))["Entertainment"]
    body: dict[str, object] = {
        "name": "Travel",
        "category_id": category_id,
        "amount": "1000.00",
        "date_from": "2026-11-01",
        "date_to": "2026-11-30",
        **extra,
    }
    response = await client.post(BASE, json=body)
    assert response.status_code == status.HTTP_201_CREATED
    plan: dict[str, Any] = response.json()
    return plan


async def _create_item(
    client: AsyncClient, name: str, amount: str, **extra: str
) -> str:
    category_id = (await _category_ids(client))["Entertainment"]
    wishlist = (await client.post("/api/v1/wishlists", json={"name": "W"})).json()
    response = await client.post(
        f"/api/v1/wishlists/{wishlist['id']}/items",
        json={"category_id": category_id, "name": name, "amount": amount, **extra},
    )
    item_id: str = response.json()["id"]
    return item_id


async def _create_spent(client: AsyncClient, account_id: str, amount: str) -> str:
    category_id = (await _category_ids(client))["Groceries"]
    response = await client.post(
        "/api/v1/spents",
        json={
            "account_id": account_id,
            "category_id": category_id,
            "amount": amount,
            "spent_at": "2026-11-10",
        },
    )
    spent_id: str = response.json()["id"]
    return spent_id


async def _join_family(
    owner: AsyncClient, member: AsyncClient, member_email: str
) -> None:
    await owner.post("/api/v1/families", json={"name": "The Smiths"})
    await _register_and_login(member, member_email)
    member_user_id = (await member.get("/api/v1/users/me")).json()["id"]
    await owner.post("/api/v1/families/members", json={"user_id": member_user_id})


async def test_create_read_update_delete(client: AsyncClient) -> None:
    """A planned spent can be created, listed, patched and deleted."""
    await _register_and_login(client, "ps1@example.com")

    plan = await _create_plan(client)
    listed = await client.get(BASE)
    patched = await client.patch(f"{BASE}/{plan['id']}", json={"amount": "1200.00"})
    deleted = await client.delete(f"{BASE}/{plan['id']}")
    missing = await client.get(f"{BASE}/{plan['id']}")

    assert plan["status"] == "planned"
    assert plan["repeat"] is False
    assert len(listed.json()) == 1
    assert patched.json()["amount"] == "1200.00"
    assert deleted.status_code == status.HTTP_204_NO_CONTENT
    assert missing.status_code == status.HTTP_404_NOT_FOUND


async def test_repeat_requires_frequency_and_date(client: AsyncClient) -> None:
    """Repeat without frequency is a 422; without date_from a 400."""
    await _register_and_login(client, "ps2@example.com")
    category_id = (await _category_ids(client))["Entertainment"]
    base = {"name": "Rent", "category_id": category_id, "amount": "900.00"}

    no_frequency = await client.post(BASE, json={**base, "repeat": True})
    no_date = await client.post(
        BASE, json={**base, "repeat": True, "frequency": "monthly"}
    )

    assert no_frequency.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert no_date.status_code == status.HTTP_400_BAD_REQUEST


async def test_family_scope_hides_private(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """A member sees a FAMILY planned spent but never a PRIVATE one."""
    await _register_and_login(client, "ps3owner@example.com")
    private = await _create_plan(client, name="Secret")
    shared = await _create_plan(client, name="Shared", visibility="family")

    async with _second_client(fastapi_app) as member:
        await _join_family(client, member, "ps3member@example.com")
        listed = await member.get(BASE, params={"scope": "family"})
        hidden = await member.get(f"{BASE}/{private['id']}")
        visible = await member.get(f"{BASE}/{shared['id']}")

    assert [p["name"] for p in listed.json()] == ["Shared"]
    assert hidden.status_code == status.HTTP_404_NOT_FOUND
    assert visible.status_code == status.HTTP_200_OK


async def test_family_member_can_update_and_delete_shared(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """A FAMILY planned spent is editable and deletable by a member."""
    await _register_and_login(client, "ps4owner@example.com")
    plan = await _create_plan(client, visibility="family")

    async with _second_client(fastapi_app) as member:
        await _join_family(client, member, "ps4member@example.com")
        patch = await member.patch(f"{BASE}/{plan['id']}", json={"name": "X"})
        delete = await member.delete(f"{BASE}/{plan['id']}")

    assert patch.status_code == status.HTTP_200_OK
    assert patch.json()["name"] == "X"
    assert delete.status_code == status.HTTP_204_NO_CONTENT


async def test_family_member_cannot_edit_private(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """A PRIVATE planned spent stays owner-only for writes."""
    await _register_and_login(client, "ps4aowner@example.com")
    plan = await _create_plan(client, visibility="private")

    async with _second_client(fastapi_app) as member:
        await _join_family(client, member, "ps4amember@example.com")
        patch = await member.patch(f"{BASE}/{plan['id']}", json={"name": "X"})
        delete = await member.delete(f"{BASE}/{plan['id']}")

    assert patch.status_code == status.HTTP_404_NOT_FOUND
    assert delete.status_code == status.HTTP_404_NOT_FOUND


async def test_realise_closes_plan(client: AsyncClient) -> None:
    """Realising a non-repeating plan closes it."""
    await _register_and_login(client, "ps5@example.com")
    plan = await _create_plan(client)

    response = await client.post(f"{BASE}/{plan['id']}/realise")

    assert response.json()["status"] == "realised"


async def test_realise_rolls_repeating_plan(client: AsyncClient) -> None:
    """Realising a monthly plan moves it to its next window."""
    await _register_and_login(client, "ps6@example.com")
    plan = await _create_plan(client, repeat=True, frequency="monthly")

    body = (await client.post(f"{BASE}/{plan['id']}/realise")).json()

    assert body["status"] == "planned"
    assert body["date_from"] == "2026-12-01"
    assert body["date_to"] == "2026-12-30"


async def test_realise_stops_after_repeat_until(client: AsyncClient) -> None:
    """A repeating plan past repeat_until is closed instead of rolled."""
    await _register_and_login(client, "ps7@example.com")
    plan = await _create_plan(
        client, repeat=True, frequency="monthly", repeat_until="2026-11-15"
    )

    body = (await client.post(f"{BASE}/{plan['id']}/realise")).json()

    assert body["status"] == "realised"


async def test_realise_other_users_plan_404(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """Another user cannot realise someone else's plan."""
    await _register_and_login(client, "ps8owner@example.com")
    plan = await _create_plan(client)

    async with _second_client(fastapi_app) as other:
        await _register_and_login(other, "ps8other@example.com")
        response = await other.post(f"{BASE}/{plan['id']}/realise")

    assert response.status_code == status.HTTP_404_NOT_FOUND


async def test_attach_two_wishlist_items(client: AsyncClient) -> None:
    """Several wishlist items attach to one plan and are listed back."""
    await _register_and_login(client, "ps9@example.com")
    plan = await _create_plan(client)
    city = await _create_item(client, "City", "100.00")
    sea = await _create_item(client, "Sea", "150.00")

    response = await client.post(
        f"{BASE}/{plan['id']}/wishlist-items", json={"item_ids": [city, sea]}
    )
    listed = await client.get(f"{BASE}/{plan['id']}/wishlist-items")

    assert response.status_code == status.HTTP_200_OK
    assert {i["name"] for i in response.json()} == {"City", "Sea"}
    assert all(i["planned_spent_id"] == plan["id"] for i in response.json())
    assert len(listed.json()) == 2


async def test_attach_moves_item_from_other_plan(client: AsyncClient) -> None:
    """Attaching an item to plan B takes it off plan A."""
    await _register_and_login(client, "ps10@example.com")
    plan_a = await _create_plan(client, name="A")
    plan_b = await _create_plan(client, name="B")
    item = await _create_item(client, "City", "100.00")

    await client.post(
        f"{BASE}/{plan_a['id']}/wishlist-items", json={"item_ids": [item]}
    )
    await client.post(
        f"{BASE}/{plan_b['id']}/wishlist-items", json={"item_ids": [item]}
    )

    a_items = await client.get(f"{BASE}/{plan_a['id']}/wishlist-items")
    b_items = await client.get(f"{BASE}/{plan_b['id']}/wishlist-items")
    assert a_items.json() == []
    assert len(b_items.json()) == 1


async def test_attach_foreign_item_rejected(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """One foreign item rejects the whole request; nothing is attached."""
    await _register_and_login(client, "ps11owner@example.com")
    plan = await _create_plan(client)
    mine = await _create_item(client, "Mine", "10.00")

    async with _second_client(fastapi_app) as other:
        await _register_and_login(other, "ps11other@example.com")
        foreign = await _create_item(other, "Theirs", "10.00")

    response = await client.post(
        f"{BASE}/{plan['id']}/wishlist-items", json={"item_ids": [mine, foreign]}
    )
    listed = await client.get(f"{BASE}/{plan['id']}/wishlist-items")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert listed.json() == []


async def test_detach_item(client: AsyncClient) -> None:
    """Detaching keeps the item; detaching an unattached item is a 400."""
    await _register_and_login(client, "ps12@example.com")
    plan = await _create_plan(client)
    item = await _create_item(client, "City", "100.00")
    other = await _create_item(client, "Sea", "150.00")
    await client.post(f"{BASE}/{plan['id']}/wishlist-items", json={"item_ids": [item]})

    detached = await client.delete(f"{BASE}/{plan['id']}/wishlist-items/{item}")
    again = await client.delete(f"{BASE}/{plan['id']}/wishlist-items/{other}")

    assert detached.status_code == status.HTTP_204_NO_CONTENT
    assert again.status_code == status.HTTP_400_BAD_REQUEST
    assert (await client.get(f"{BASE}/{plan['id']}/wishlist-items")).json() == []


async def test_delete_plan_keeps_items(client: AsyncClient) -> None:
    """Deleting a plan leaves its wishlist items with no planned spent."""
    await _register_and_login(client, "ps13@example.com")
    plan = await _create_plan(client)
    item = await _create_item(client, "City", "100.00")
    await client.post(f"{BASE}/{plan['id']}/wishlist-items", json={"item_ids": [item]})

    await client.delete(f"{BASE}/{plan['id']}")

    wishlists = (await client.get("/api/v1/wishlists")).json()
    items = (await client.get(f"/api/v1/wishlists/{wishlists[0]['id']}/items")).json()
    assert [i["planned_spent_id"] for i in items] == [None]


async def test_family_member_does_not_see_private_item(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """A PRIVATE item on a FAMILY plan stays hidden from a member."""
    await _register_and_login(client, "ps14owner@example.com")
    plan = await _create_plan(client, visibility="family")
    shared = await _create_item(client, "Shared", "10.00", visibility="family")
    private = await _create_item(client, "Private", "20.00", visibility="private")
    await client.post(
        f"{BASE}/{plan['id']}/wishlist-items", json={"item_ids": [shared, private]}
    )

    async with _second_client(fastapi_app) as member:
        await _join_family(client, member, "ps14member@example.com")
        listed = await member.get(f"{BASE}/{plan['id']}/wishlist-items")

    assert listed.status_code == status.HTTP_200_OK
    assert [i["name"] for i in listed.json()] == ["Shared"]


async def test_attach_spents_many(client: AsyncClient) -> None:
    """Several spents attach to one plan and carry its id."""
    await _register_and_login(client, "ps15@example.com")
    plan = await _create_plan(client)
    account_id = await _create_account(client)
    spents = [await _create_spent(client, account_id, a) for a in ("1", "2", "3")]

    response = await client.post(
        f"{BASE}/{plan['id']}/spents", json={"spent_ids": spents}
    )

    assert response.status_code == status.HTTP_200_OK
    assert len(response.json()) == 3
    assert all(s["planned_spent_id"] == plan["id"] for s in response.json())


async def test_attach_spent_moves(client: AsyncClient) -> None:
    """Attaching a spent to plan B takes it off plan A."""
    await _register_and_login(client, "ps16@example.com")
    plan_a = await _create_plan(client, name="A")
    plan_b = await _create_plan(client, name="B")
    spent = await _create_spent(client, await _create_account(client), "5")

    await client.post(f"{BASE}/{plan_a['id']}/spents", json={"spent_ids": [spent]})
    await client.post(f"{BASE}/{plan_b['id']}/spents", json={"spent_ids": [spent]})

    assert (await client.get(f"{BASE}/{plan_a['id']}/spents")).json() == []
    assert len((await client.get(f"{BASE}/{plan_b['id']}/spents")).json()) == 1


async def test_attach_foreign_spent_rejected(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """One foreign spent rejects the whole request; nothing is attached."""
    await _register_and_login(client, "ps17owner@example.com")
    plan = await _create_plan(client)
    mine = await _create_spent(client, await _create_account(client), "5")

    async with _second_client(fastapi_app) as other:
        await _register_and_login(other, "ps17other@example.com")
        foreign = await _create_spent(other, await _create_account(other), "6")

    response = await client.post(
        f"{BASE}/{plan['id']}/spents", json={"spent_ids": [mine, foreign]}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert (await client.get(f"{BASE}/{plan['id']}/spents")).json() == []


async def test_detach_spent_keeps_spent(client: AsyncClient) -> None:
    """Detaching a spent keeps it, with no planned spent."""
    await _register_and_login(client, "ps18@example.com")
    plan = await _create_plan(client)
    spent = await _create_spent(client, await _create_account(client), "5")
    await client.post(f"{BASE}/{plan['id']}/spents", json={"spent_ids": [spent]})

    response = await client.delete(f"{BASE}/{plan['id']}/spents/{spent}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    listed = (await client.get("/api/v1/spents")).json()
    assert [s["planned_spent_id"] for s in listed] == [None]


async def test_delete_plan_keeps_spents(client: AsyncClient) -> None:
    """Deleting a plan leaves its spents with no planned spent."""
    await _register_and_login(client, "ps19@example.com")
    plan = await _create_plan(client)
    spent = await _create_spent(client, await _create_account(client), "5")
    await client.post(f"{BASE}/{plan['id']}/spents", json={"spent_ids": [spent]})

    await client.delete(f"{BASE}/{plan['id']}")

    listed = (await client.get("/api/v1/spents")).json()
    assert [s["planned_spent_id"] for s in listed] == [None]
