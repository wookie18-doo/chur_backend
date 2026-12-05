from decimal import Decimal

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette import status

NOVEMBER = {"date_from": "2026-11-01", "date_to": "2026-11-30"}


async def _register_and_login(client: AsyncClient, email: str) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct horse battery staple"},
    )
    await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct horse battery staple"},
    )


async def _category_ids(client: AsyncClient) -> dict[str, int]:
    response = await client.get("/api/v1/categories", params={"kind": "expense"})
    return {c["name"]: c["id"] for c in response.json()}


async def _create_account(client: AsyncClient) -> str:
    response = await client.post(
        "/api/v1/accounts",
        json={"name": "Wise EUR", "kind": "bank", "currency": "EUR"},
    )
    account_id: str = response.json()["id"]
    return account_id


async def _add_item(
    client: AsyncClient, wishlist_id: str, category_id: int, name: str, **extra: str
) -> None:
    await client.post(
        f"/api/v1/wishlists/{wishlist_id}/items",
        json={"category_id": category_id, "name": name, **extra},
    )


async def test_planned_spents_grouped_by_category(client: AsyncClient) -> None:
    """Items planned in range are grouped by category; others are left out."""
    await _register_and_login(client, "an1@example.com")
    categories = await _category_ids(client)
    housing, transport = categories["Housing"], categories["Transport"]
    dated = (await client.post("/api/v1/wishlists", json={"name": "Misc"})).json()
    november = (
        await client.post(
            "/api/v1/wishlists",
            json={
                "name": "November",
                "date_from": "2026-11-01",
                "date_to": "2026-11-30",
            },
        )
    ).json()
    await _add_item(
        client, dated["id"], housing, "Rent", amount="900.00", planned_date="2026-11-05"
    )
    await _add_item(
        client,
        dated["id"],
        housing,
        "December rent",
        amount="900.00",
        planned_date="2026-12-05",
    )
    await _add_item(
        client,
        dated["id"],
        transport,
        "Train pass",
        amount="60.00",
        planned_date="2026-10-25",
        planned_date_to="2026-11-02",
    )
    await _add_item(client, dated["id"], transport, "Someday car", amount="9000.00")
    await _add_item(client, november["id"], housing, "Bills", amount="150.00")

    response = await client.get(
        "/api/v1/analytic/category/wishlist/planned", params=NOVEMBER
    )

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["total"] == "1110.00"
    groups = {g["category_id"]: g for g in body["categories"]}
    assert groups[housing]["total"] == "1050.00"
    assert {i["name"] for i in groups[housing]["items"]} == {"Rent", "Bills"}
    assert groups[transport]["total"] == "60.00"
    assert body["categories"][0]["category_id"] == housing


async def test_completed_spents_grouped_by_category(client: AsyncClient) -> None:
    """Spents within the range are grouped by category, largest first."""
    await _register_and_login(client, "an2@example.com")
    categories = await _category_ids(client)
    groceries, health = categories["Groceries"], categories["Health"]
    account_id = await _create_account(client)
    for category_id, amount, spent_at in (
        (groceries, "30.00", "2026-11-03"),
        (groceries, "20.00", "2026-11-30"),
        (health, "80.00", "2026-11-15"),
        (health, "500.00", "2026-10-31"),
    ):
        await client.post(
            "/api/v1/spents",
            json={
                "account_id": account_id,
                "category_id": category_id,
                "amount": amount,
                "spent_at": spent_at,
            },
        )

    response = await client.get(
        "/api/v1/analytic/category/wishlist/completed", params=NOVEMBER
    )

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["total"] == "130.00"
    assert [g["category_id"] for g in body["categories"]] == [health, groceries]
    assert body["categories"][1]["total"] == "50.00"
    assert len(body["categories"][1]["spents"]) == 2


async def test_analytic_rejects_inverted_range(client: AsyncClient) -> None:
    """date_from after date_to is a 400; a missing range is a 422."""
    await _register_and_login(client, "an3@example.com")

    inverted = await client.get(
        "/api/v1/analytic/category/wishlist/completed",
        params={"date_from": "2026-11-30", "date_to": "2026-11-01"},
    )
    missing = await client.get("/api/v1/analytic/category/wishlist/planned")

    assert inverted.status_code == status.HTTP_400_BAD_REQUEST
    assert missing.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


async def test_planned_spents_family_scope_hides_private_items(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """With scope=family a member sees shared items, never private ones."""
    await _register_and_login(client, "an4owner@example.com")
    housing = (await _category_ids(client))["Housing"]
    await client.post("/api/v1/families", json={"name": "The Smiths"})
    shared = (
        await client.post(
            "/api/v1/wishlists", json={"name": "Shared", "visibility": "family"}
        )
    ).json()
    private = (await client.post("/api/v1/wishlists", json={"name": "Mine"})).json()
    await _add_item(
        client,
        shared["id"],
        housing,
        "Sofa",
        amount="400.00",
        planned_date="2026-11-10",
    )
    await _add_item(
        client,
        shared["id"],
        housing,
        "Gift",
        amount="50.00",
        planned_date="2026-11-10",
        visibility="private",
    )
    await _add_item(
        client,
        private["id"],
        housing,
        "Watch",
        amount="300.00",
        planned_date="2026-11-10",
    )

    async with AsyncClient(
        transport=ASGITransport(fastapi_app), base_url="http://test", timeout=2.0
    ) as member:
        await _register_and_login(member, "an4member@example.com")
        member_user_id = (await member.get("/api/v1/users/me")).json()["id"]
        await client.post("/api/v1/families/members", json={"user_id": member_user_id})

        family = await member.get(
            "/api/v1/analytic/category/wishlist/planned",
            params={**NOVEMBER, "scope": "family"},
        )
        me = await member.get(
            "/api/v1/analytic/category/wishlist/planned", params=NOVEMBER
        )

    assert family.json()["total"] == "400.00"
    assert [i["name"] for i in family.json()["categories"][0]["items"]] == ["Sofa"]
    assert me.json()["categories"] == []


async def _plan(client: AsyncClient, name: str, amount: str, **extra: object) -> str:
    category_id = (await _category_ids(client))["Entertainment"]
    response = await client.post(
        "/api/v1/planned-spents",
        json={"name": name, "category_id": category_id, "amount": amount, **extra},
    )
    plan_id: str = response.json()["id"]
    return plan_id


async def _spent(
    client: AsyncClient,
    account_id: str,
    amount: str,
    *,
    spent_at: str = "2026-11-10",
    plan_id: str | None = None,
    visibility: str = "private",
) -> str:
    category_id = (await _category_ids(client))["Groceries"]
    response = await client.post(
        "/api/v1/spents",
        json={
            "account_id": account_id,
            "category_id": category_id,
            "amount": amount,
            "spent_at": spent_at,
            "visibility": visibility,
        },
    )
    spent_id: str = response.json()["id"]
    if plan_id is not None:
        await client.post(
            f"/api/v1/planned-spents/{plan_id}/spents", json={"spent_ids": [spent_id]}
        )
    return spent_id


async def _wishlist_item(
    client: AsyncClient, plan_id: str, name: str, amount: str, **extra: str
) -> None:
    category_id = (await _category_ids(client))["Entertainment"]
    wishlist = (await client.post("/api/v1/wishlists", json={"name": name})).json()
    item = await client.post(
        f"/api/v1/wishlists/{wishlist['id']}/items",
        json={"category_id": category_id, "name": name, "amount": amount, **extra},
    )
    await client.post(
        f"/api/v1/planned-spents/{plan_id}/wishlist-items",
        json={"item_ids": [item.json()["id"]]},
    )


NOV_WINDOW = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
GROUPS_URL = "/api/v1/analytic/planned/spents"


async def test_old_analytic_routes_gone(client: AsyncClient) -> None:
    """The pre-rename completed route no longer exists."""
    await _register_and_login(client, "an20@example.com")

    response = await client.get("/api/v1/analytic/completed/spents", params=NOVEMBER)

    assert response.status_code == status.HTTP_404_NOT_FOUND


async def test_completed_filter_by_planned_link(client: AsyncClient) -> None:
    """planned=attached/unattached/all split the completed analytic."""
    await _register_and_login(client, "an21@example.com")
    account_id = await _create_account(client)
    plan_id = await _plan(client, "Food", "300.00", **NOV_WINDOW)
    await _spent(client, account_id, "10.00", plan_id=plan_id)
    await _spent(client, account_id, "20.00", plan_id=plan_id)
    await _spent(client, account_id, "5.00")
    url = "/api/v1/analytic/category/wishlist/completed"

    attached = await client.get(url, params={**NOVEMBER, "planned": "attached"})
    unattached = await client.get(url, params={**NOVEMBER, "planned": "unattached"})
    everything = await client.get(url, params=NOVEMBER)
    all_explicit = await client.get(url, params={**NOVEMBER, "planned": "all"})
    invalid = await client.get(url, params={**NOVEMBER, "planned": "nope"})

    assert attached.json()["total"] == "30.00"
    assert unattached.json()["total"] == "5.00"
    assert everything.json()["total"] == "35.00"
    assert all_explicit.json()["total"] == "35.00"
    assert invalid.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


async def test_planned_spents_analytic_groups(client: AsyncClient) -> None:
    """Spents and items bucket under their plans; the rest is unknown."""
    await _register_and_login(client, "an22@example.com")
    account_id = await _create_account(client)
    travel = await _plan(client, "Travel", "1000.00", **NOV_WINDOW)
    rent = await _plan(client, "Rent", "900.00", **NOV_WINDOW)
    await _wishlist_item(client, travel, "City", "100.00")
    await _wishlist_item(client, travel, "Sea", "150.00")
    await _spent(client, account_id, "120.00", plan_id=travel)
    await _spent(client, account_id, "900.00", plan_id=rent)
    await _spent(client, account_id, "30.00")

    response = await client.get(GROUPS_URL, params=NOVEMBER)

    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    groups = {g["planned_spent"]["name"]: g for g in body["groups"]}
    assert len(body["groups"]) == 2
    assert groups["Travel"]["items_total"] == "250.00"
    assert groups["Travel"]["spents_total"] == "120.00"
    assert groups["Travel"]["remaining"] == "880.00"
    assert body["unknown"]["total"] == "30.00"
    assert len(body["unknown"]["spents"]) == 1
    assert body["spents_total"] == "1050.00"
    assert body["planned_total"] == "1900.00"


async def test_attached_spent_outside_window_not_unknown(
    client: AsyncClient,
) -> None:
    """A plan with a December window still shows a November attached spent."""
    await _register_and_login(client, "an23@example.com")
    account_id = await _create_account(client)
    plan_id = await _plan(
        client, "Later", "500.00", date_from="2026-12-01", date_to="2026-12-31"
    )
    await _spent(client, account_id, "40.00", plan_id=plan_id)

    body = (await client.get(GROUPS_URL, params=NOVEMBER)).json()

    assert [g["planned_spent"]["name"] for g in body["groups"]] == ["Later"]
    assert body["groups"][0]["spents_total"] == "40.00"
    assert body["unknown"]["spents"] == []


async def test_overspend_negative_remaining(client: AsyncClient) -> None:
    """Spending past the budget gives a negative remaining."""
    await _register_and_login(client, "an24@example.com")
    account_id = await _create_account(client)
    plan_id = await _plan(client, "Small", "100.00", **NOV_WINDOW)
    await _spent(client, account_id, "130.00", plan_id=plan_id)

    body = (await client.get(GROUPS_URL, params=NOVEMBER)).json()

    assert body["groups"][0]["remaining"] == "-30.00"


async def test_spents_outside_range_excluded(client: AsyncClient) -> None:
    """An attached spent dated October is in neither group nor totals."""
    await _register_and_login(client, "an25@example.com")
    account_id = await _create_account(client)
    plan_id = await _plan(client, "Food", "300.00", **NOV_WINDOW)
    await _spent(client, account_id, "50.00", spent_at="2026-10-20", plan_id=plan_id)

    body = (await client.get(GROUPS_URL, params=NOVEMBER)).json()

    assert body["groups"][0]["spents"] == []
    assert Decimal(body["spents_total"]) == 0


async def test_undated_plan_without_spents_absent(client: AsyncClient) -> None:
    """An undated plan with no in-range spent is not listed."""
    await _register_and_login(client, "an26@example.com")
    await _plan(client, "Someday", "5000.00")

    body = (await client.get(GROUPS_URL, params=NOVEMBER)).json()

    assert body["groups"] == []


async def test_planned_spents_family_scope_hides_private(
    client: AsyncClient, fastapi_app: FastAPI
) -> None:
    """A member never sees the owner's private plan, spents or items."""
    await _register_and_login(client, "an27owner@example.com")
    account_id = await _create_account(client)
    await client.post("/api/v1/families", json={"name": "The Smiths"})
    shared = await _plan(client, "Shared", "100.00", visibility="family", **NOV_WINDOW)
    private = await _plan(client, "Secret", "200.00", **NOV_WINDOW)
    await _wishlist_item(client, shared, "Open", "10.00", visibility="family")
    await _wishlist_item(client, shared, "Hidden", "20.00", visibility="private")
    await _spent(client, account_id, "15.00", plan_id=shared, visibility="family")
    await _spent(client, account_id, "25.00", plan_id=shared)
    await _spent(client, account_id, "35.00", plan_id=private)
    await _spent(client, account_id, "45.00")

    async with AsyncClient(
        transport=ASGITransport(fastapi_app), base_url="http://test", timeout=2.0
    ) as member:
        await _register_and_login(member, "an27member@example.com")
        member_id = (await member.get("/api/v1/users/me")).json()["id"]
        await client.post("/api/v1/families/members", json={"user_id": member_id})
        body = (
            await member.get(GROUPS_URL, params={**NOVEMBER, "scope": "family"})
        ).json()

    assert [g["planned_spent"]["name"] for g in body["groups"]] == ["Shared"]
    group = body["groups"][0]
    assert [i["name"] for i in group["items"]] == ["Open"]
    assert group["spents_total"] == "15.00"
    assert body["unknown"]["spents"] == []
    assert body["spents_total"] == "15.00"


async def test_planned_spents_bad_range_400(client: AsyncClient) -> None:
    """date_from after date_to is a 400."""
    await _register_and_login(client, "an28@example.com")

    response = await client.get(
        GROUPS_URL, params={"date_from": "2026-11-30", "date_to": "2026-11-01"}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


async def test_wishlist_items_shown_regardless_of_their_dates(
    client: AsyncClient,
) -> None:
    """An item planned in March still lists under a November plan."""
    await _register_and_login(client, "an29@example.com")
    plan_id = await _plan(client, "Trip", "1000.00", **NOV_WINDOW)
    await _wishlist_item(client, plan_id, "Early", "80.00", planned_date="2026-03-05")

    body = (await client.get(GROUPS_URL, params=NOVEMBER)).json()

    assert [i["name"] for i in body["groups"][0]["items"]] == ["Early"]
