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

    response = await client.get("/api/v1/analytic/planned/spents", params=NOVEMBER)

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

    response = await client.get("/api/v1/analytic/completed/spents", params=NOVEMBER)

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
        "/api/v1/analytic/completed/spents",
        params={"date_from": "2026-11-30", "date_to": "2026-11-01"},
    )
    missing = await client.get("/api/v1/analytic/planned/spents")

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
            "/api/v1/analytic/planned/spents", params={**NOVEMBER, "scope": "family"}
        )
        me = await member.get("/api/v1/analytic/planned/spents", params=NOVEMBER)

    assert family.json()["total"] == "400.00"
    assert [i["name"] for i in family.json()["categories"][0]["items"]] == ["Sofa"]
    assert me.json()["categories"] == []
