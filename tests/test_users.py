from httpx import AsyncClient
from starlette import status

PASSWORD = "correct horse battery staple"  # noqa: S105


async def _register_and_login(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == status.HTTP_201_CREATED
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert login.status_code == status.HTTP_200_OK


async def test_delete_current_user_requires_auth(client: AsyncClient) -> None:
    """Anonymous requests can't delete anything."""
    response = await client.delete("/api/v1/users/me")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


async def test_delete_current_user(client: AsyncClient) -> None:
    """Deleting removes the user and their data, and ends the session."""
    await _register_and_login(client, "gone@example.com")
    family = await client.post("/api/v1/families", json={"name": "Solo"})
    assert family.status_code == status.HTTP_201_CREATED

    response = await client.delete("/api/v1/users/me")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert (await client.get("/api/v1/users/me")).status_code == (
        status.HTTP_401_UNAUTHORIZED
    )
    relogin = await client.post(
        "/api/v1/auth/login",
        json={"email": "gone@example.com", "password": PASSWORD},
    )
    assert relogin.status_code == status.HTTP_401_UNAUTHORIZED


async def test_delete_account_page(client: AsyncClient) -> None:
    """The web deletion page is public."""
    response = await client.get("/delete-account")

    assert response.status_code == status.HTTP_200_OK
    assert "Delete account" in response.text


async def test_update_current_user(client: AsyncClient) -> None:
    """PATCH /users/me changes only the fields sent."""
    await _register_and_login(client, "edit@example.com")

    response = await client.patch(
        "/api/v1/users/me", json={"first_name": "Ann", "username": "ann"}
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["first_name"] == "Ann"
    assert response.json()["username"] == "ann"
    assert response.json()["email"] == "edit@example.com"


async def test_update_current_user_conflict(client: AsyncClient) -> None:
    """A username already taken by someone else is a 409."""
    await _register_and_login(client, "first@example.com")
    await client.patch("/api/v1/users/me", json={"username": "taken"})
    await client.post("/api/v1/auth/logout")
    await _register_and_login(client, "second@example.com")

    response = await client.patch("/api/v1/users/me", json={"username": "taken"})

    assert response.status_code == status.HTTP_409_CONFLICT


async def test_settings_default_to_eur(client: AsyncClient) -> None:
    """A user who never saved settings gets the defaults."""
    await _register_and_login(client, "settings1@example.com")

    response = await client.get("/api/v1/users/me/settings")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"currency": "EUR"}


async def test_update_settings_currency(client: AsyncClient) -> None:
    """Patching settings stores the currency and returns it on read."""
    await _register_and_login(client, "settings2@example.com")

    patched = await client.patch("/api/v1/users/me/settings", json={"currency": "USD"})
    again = await client.patch("/api/v1/users/me/settings", json={"currency": "GBP"})
    read = await client.get("/api/v1/users/me/settings")

    assert patched.json() == {"currency": "USD"}
    assert again.json() == {"currency": "GBP"}
    assert read.json() == {"currency": "GBP"}


async def test_update_settings_rejects_unknown_currency(client: AsyncClient) -> None:
    """Only active currencies may be chosen."""
    await _register_and_login(client, "settings3@example.com")

    response = await client.patch("/api/v1/users/me/settings", json={"currency": "XXX"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST


async def test_delete_user_with_settings(client: AsyncClient) -> None:
    """Saved settings don't block deleting the user."""
    await _register_and_login(client, "settings4@example.com")
    await client.patch("/api/v1/users/me/settings", json={"currency": "USD"})

    response = await client.delete("/api/v1/users/me")

    assert response.status_code == status.HTTP_204_NO_CONTENT
