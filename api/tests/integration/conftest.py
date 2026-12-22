"""Fixtures for the account, booking and Google Calendar tests."""

from __future__ import annotations

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import create_app
from app.settings import settings
from tests.integration.helpers import FakeGoogle


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret", "test-secret-" + "x" * 32)
    monkeypatch.setattr(settings, "allowed_emails", "")


@pytest.fixture
def google_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "secret")
    monkeypatch.setattr(settings, "google_token_encryption_key", Fernet.generate_key().decode())


@pytest.fixture
def fake() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
async def app_client(
    sessionmaker: async_sessionmaker[AsyncSession], fake: FakeGoogle
) -> httpx.AsyncClient:
    app = create_app()
    app.state.sessionmaker = sessionmaker
    app.state.google_transport = httpx.MockTransport(fake)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


ADMIN_EMAIL = "admin@example.com"


@pytest.fixture
def admin_emails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_emails", ADMIN_EMAIL)
