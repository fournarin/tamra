"""Password auth with sessions — record 014."""

from typing import Any

import pytest

from tamra.auth.passwords import hash_password, verify_password
from tamra.main import create_app

Api = Any
CREDS = {"email": "Student@Example.com", "password": "correct horse", "display_name": "S"}


async def test_signup_logs_in_and_lowercases_the_email(api: Api) -> None:
    response = await api.client.post("/api/v1/auth/signup", json=CREDS)
    assert response.status_code == 201
    assert response.json()["user"]["email"] == "student@example.com"
    assert "tamra_session" in response.headers["set-cookie"]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "samesite=strict" in response.headers["set-cookie"].lower()


async def test_a_duplicate_email_is_409(api: Api) -> None:
    await api.client.post("/api/v1/auth/signup", json=CREDS)
    again = await api.client.post(
        "/api/v1/auth/signup", json={**CREDS, "email": "student@EXAMPLE.com"}
    )
    assert again.status_code == 409


async def test_a_wrong_password_and_an_unknown_email_get_the_same_answer(api: Api) -> None:
    await api.client.post("/api/v1/auth/signup", json=CREDS)
    wrong = await api.client.post(
        "/api/v1/auth/login", json={"email": CREDS["email"], "password": "wrong password"}
    )
    unknown = await api.client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever1"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_required_auth_refuses_anonymous_and_accepts_a_bearer(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(auth_required="true")
    api.client.cookies.clear()
    assert (await api.client.get("/api/v1/documents")).status_code == 401
    assert (await api.client.get("/api/v1/auth/me")).json() == {"auth_required": True, "user": None}

    token = (await api.client.post("/api/v1/auth/signup", json=CREDS)).json()["token"]
    api.client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    assert (await api.client.get("/api/v1/documents", headers=headers)).status_code == 200

    await api.client.post("/api/v1/auth/logout", headers=headers)
    assert (await api.client.get("/api/v1/documents", headers=headers)).status_code == 401


async def test_without_auth_requests_are_attributed_to_the_demo_user(api: Api) -> None:
    me = (await api.client.get("/api/v1/auth/me")).json()
    assert me["auth_required"] is False and me["user"]["email"] == "demo@tamra.local"
    login = await api.client.post(
        "/api/v1/auth/login", json={"email": "demo@tamra.local", "password": "anything1"}
    )
    assert login.status_code == 401


async def test_chat_sessions_belong_to_their_user(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(auth_required="true")
    a = (await api.client.post("/api/v1/auth/signup", json=CREDS)).json()["token"]
    b = (
        await api.client.post("/api/v1/auth/signup", json={**CREDS, "email": "other@example.com"})
    ).json()["token"]
    api.client.cookies.clear()
    chat = (
        await api.client.post(
            "/api/v1/chat/sessions", json={}, headers={"Authorization": f"Bearer {a}"}
        )
    ).json()["id"]
    other = await api.client.get(
        f"/api/v1/chat/sessions/{chat}", headers={"Authorization": f"Bearer {b}"}
    )
    assert other.status_code == 404


def test_production_refuses_to_start_without_auth(configure) -> None:  # type: ignore[no-untyped-def]
    configure(environment="production", auth_required="false")
    with pytest.raises(RuntimeError, match="AUTH_REQUIRED"):
        create_app()


def test_hashes_are_salted_and_verify() -> None:
    first, second = hash_password("secret pass"), hash_password("secret pass")
    assert first != second and first.startswith("scrypt$")
    assert verify_password("secret pass", first)
    assert not verify_password("secret pasS", first)
    assert not verify_password("secret pass", "!")
    assert not verify_password("secret pass", "bcrypt$x$y$z$a$b")
