"""Accounts, as in ~/travel-bot: register, sign in, who am I; tokens expire; emails limited."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth import create_access_token
from app.infra.models import User
from app.settings import settings
from tests.integration.helpers import register

pytestmark = pytest.mark.db


async def test_register_login_and_me(
    app_client: httpx.AsyncClient, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    auth = await register(app_client, "Matthew@Example.com", name="Matthew")
    me = (await app_client.get("/v1/auth/me", headers=auth)).json()
    assert me["email"] == "matthew@example.com" and me["display_name"] == "Matthew"
    assert me["google_calendar_connected"] is False

    r = await app_client.post(
        "/v1/auth/login", json={"email": "matthew@example.com", "password": "correct horse"}
    )
    assert r.status_code == 200 and r.json()["user"]["id"] == me["id"]

    async with sessionmaker() as s:
        user = (await s.execute(select(User))).scalar_one()
    assert user.hashed_password.startswith("$2") and "correct horse" not in user.hashed_password


async def test_duplicate_email_case_insensitive(app_client: httpx.AsyncClient) -> None:
    await register(app_client, "a@example.com")
    r = await app_client.post(
        "/v1/auth/register", json={"email": "A@EXAMPLE.COM", "password": "another pass"}
    )
    assert r.status_code == 400


async def test_wrong_password_and_unknown_email_look_the_same(
    app_client: httpx.AsyncClient,
) -> None:
    await register(app_client, "a@example.com")
    wrong = await app_client.post(
        "/v1/auth/login", json={"email": "a@example.com", "password": "nope"}
    )
    unknown = await app_client.post(
        "/v1/auth/login", json={"email": "z@example.com", "password": "nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_short_password_is_refused(app_client: httpx.AsyncClient) -> None:
    r = await app_client.post(
        "/v1/auth/register", json={"email": "a@example.com", "password": "short"}
    )
    assert r.status_code == 422


async def test_missing_bad_and_expired_tokens_are_401(app_client: httpx.AsyncClient) -> None:
    assert (await app_client.get("/v1/auth/me")).status_code == 401
    bad = {"Authorization": "Bearer not.a.token"}
    assert (await app_client.get("/v1/auth/me", headers=bad)).status_code == 401
    auth = await register(app_client, "a@example.com")
    uid = (await app_client.get("/v1/auth/me", headers=auth)).json()["id"]
    old = create_access_token(uid, now=datetime.now(UTC) - timedelta(hours=25))
    r = await app_client.get("/v1/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and "expired" in r.json()["detail"]


async def test_allowed_emails_limits_who_can_register(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "allowed_emails", "me@example.com, Her@Example.com")
    await register(app_client, "her@example.com")
    r = await app_client.post(
        "/v1/auth/register", json={"email": "stranger@example.com", "password": "long enough"}
    )
    assert r.status_code == 403


async def test_no_secret_means_sign_in_is_off(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "jwt_secret", "")
    r = await app_client.post(
        "/v1/auth/register", json={"email": "a@example.com", "password": "long enough"}
    )
    assert r.status_code == 503


async def test_sign_in_slows_down_after_repeated_failures(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routes import auth as auth_routes

    monkeypatch.setattr(settings, "login_attempts", 3)
    monkeypatch.setattr(auth_routes, "_failures", auth_routes.defaultdict(auth_routes.deque))
    await register(app_client, "guess@example.com")
    wrong = {"email": "guess@example.com", "password": "not-the-password"}
    for _ in range(3):
        assert (await app_client.post("/v1/auth/login", json=wrong)).status_code == 401
    # Even the right password waits now: guessing can't continue at full speed.
    right = {"email": "Guess@example.com", "password": "correct horse"}
    assert (await app_client.post("/v1/auth/login", json=right)).status_code == 429
