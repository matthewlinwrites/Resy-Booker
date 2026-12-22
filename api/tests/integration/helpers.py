"""Shared by the account, booking and Google Calendar tests: a fake Google and sign-in helpers.

Google is replaced by an httpx.MockTransport. Each Google account has its own calendar in the
fake, and an access token only reaches the calendar of the account it was issued to, so tests can
show that one person's requests never touch another person's calendar.
"""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.infra import google_calendar as gc


def id_token(email: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"header.{payload}.sig"


class FakeGoogle:
    """Just enough of Google's token and Calendar endpoints. The OAuth code is the account."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.calendars: dict[str, dict[str, dict[str, Any]]] = {}  # account -> event id -> event
        self.tokens: dict[str, str] = {}  # access token -> account
        self.issued = 0
        self.refresh_fails = False
        self.extra: dict[str, list[dict[str, Any]]] = {}  # account -> events already there

    def events_of(self, account: str) -> dict[str, dict[str, Any]]:
        return self.calendars.setdefault(account, {})

    def _issue(self, account: str) -> str:
        self.issued += 1
        token = f"at-{self.issued}"
        self.tokens[token] = account
        return token

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        url = str(req.url)
        if url == gc.TOKEN_URL:
            form = parse_qs(req.content.decode())
            if form["grant_type"] == ["refresh_token"]:
                if self.refresh_fails:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                account = form["refresh_token"][0].removeprefix("rt-")
                return httpx.Response(
                    200, json={"access_token": self._issue(account), "expires_in": 3600}
                )
            account = form["code"][0]
            return httpx.Response(
                200,
                json={
                    "access_token": self._issue(account),
                    "expires_in": 3600,
                    "refresh_token": f"rt-{account}",
                    "scope": "openid https://www.googleapis.com/auth/calendar.events email",
                    "id_token": id_token(account),
                },
            )
        if url.startswith(gc.REVOKE_URL):
            return httpx.Response(200)
        if url.startswith(gc.EVENTS_URL):
            account = self.tokens.get(req.headers["authorization"].removeprefix("Bearer "))
            if account is None:
                return httpx.Response(401)
            events = self.events_of(account)
            if req.method == "GET" and "privateExtendedProperty" not in req.url.params:
                # Listing, in two pages so paging is exercised.
                if req.url.params.get("pageToken") != "p2":
                    page1 = self.extra.get(account, [])
                    return httpx.Response(200, json={"items": page1, "nextPageToken": "p2"})
                return httpx.Response(200, json={"items": list(events.values())})
            if req.method == "GET":
                want = req.url.params["privateExtendedProperty"].split("=", 1)[1]
                items = [
                    e for e in events.values() if e["extendedProperties"]["private"][gc.TAG] == want
                ]
                return httpx.Response(200, json={"items": items})
            if req.method == "POST":
                eid = f"ev{self.issued}x{len(events) + 1}"
                e = json.loads(req.content) | {"id": eid}
                e["htmlLink"] = f"https://calendar.google.com/event?eid={eid}"
                events[eid] = e
                return httpx.Response(200, json=e)
            if req.method == "PATCH":
                eid = url.rsplit("/", 1)[1]
                if eid not in events:
                    return httpx.Response(404)
                events[eid] |= json.loads(req.content)
                return httpx.Response(200, json=events[eid])
            if req.method == "DELETE":
                eid = url.rsplit("/", 1)[1]
                return httpx.Response(204 if events.pop(eid, None) else 410)
        return httpx.Response(404)


async def register(
    client: httpx.AsyncClient, email: str, password: str = "correct horse", name: str = ""
) -> dict[str, str]:
    """Create an account and return the Authorization header for it."""
    r = await client.post(
        "/v1/auth/register", json={"email": email, "password": password, "display_name": name}
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def connect_google(client: httpx.AsyncClient, auth: dict[str, str], account: str) -> None:
    """Run the OAuth round trip for the signed-in user, as Google account ``account``."""
    r = await client.get("/v1/google/auth-url", headers=auth)
    assert r.status_code == 200, r.text
    state = parse_qs(urlsplit(r.json()["auth_url"]).query)["state"][0]
    r = await client.get("/v1/google/callback", params={"state": state, "code": account})
    assert r.status_code == 307 and r.headers["location"].endswith("/?google=connected")
