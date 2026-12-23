"""Google Calendar for the household: OAuth tokens, refresh, and the two events the app writes.

Modelled on ~/travel-bot's integration: each account connects its own calendar (offline OAuth,
Fernet-encrypted tokens, refresh when within 5 minutes of expiry). One difference: the only scope
is calendar.events (plus openid/email to show which Google account is connected).

The app never invents a time: a dinner event uses the time the diner said they booked, and an
opening reminder uses the release time computed from the venue's rule.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import secrets
import time as _time
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.models import GoogleToken
from app.settings import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"
STATE_TTL_SECONDS = 600
TZ = "America/Los_Angeles"  # every venue in scope is in the Bay Area
TAG = "tablefortwo_id"  # private extended property: finds an event we already made


class GoogleError(Exception):
    """Something the diner should see, e.g. "Google Calendar isn't connected"."""


def configured() -> bool:
    return bool(
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_token_encryption_key
    )


def _fernet() -> Fernet:
    if not settings.google_token_encryption_key:
        raise GoogleError("GOOGLE_TOKEN_ENCRYPTION_KEY is not set")
    return Fernet(settings.google_token_encryption_key.encode())


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(cipher: str) -> str:
    try:
        return _fernet().decrypt(cipher.encode()).decode()
    except InvalidToken as e:
        raise GoogleError("stored Google token can't be read; reconnect Google Calendar") from e


# --- OAuth state: signed, short-lived, so a callback can't be forged from another site ---------


def _state_key() -> bytes:
    return hashlib.sha256(
        f"state:{settings.google_client_secret}:{settings.google_token_encryption_key}".encode()
    ).digest()


def make_state(user_id: int, now: float | None = None) -> str:
    """Names who started connecting: Google's redirect back carries no sign-in, only this."""
    exp = int((now if now is not None else _time.time()) + STATE_TTL_SECONDS)
    body = f"{user_id}.{secrets.token_urlsafe(12)}.{exp}"
    sig = hmac.new(_state_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def check_state(state: str, now: float | None = None) -> int | None:
    """The user id a valid, unexpired state was made for; None for anything else."""
    try:
        uid, nonce, exp, sig = state.split(".")
        user_id, expires = int(uid), int(exp)
    except ValueError:
        return None
    good = hmac.new(_state_key(), f"{uid}.{nonce}.{exp}".encode(), hashlib.sha256).hexdigest()
    fresh = (now if now is not None else _time.time()) < expires
    return user_id if hmac.compare_digest(sig, good) and fresh else None


def auth_url(state: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",  # always returns a refresh token
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{httpx.QueryParams(params)}"


def _email_from_id_token(id_token: str | None) -> str | None:
    """The id_token came straight from Google's token endpoint over TLS, so its claims are read
    without verifying the signature (Google's documented allowance for this case)."""
    if not id_token:
        return None
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    email = claims.get("email")
    return str(email) if email else None


async def exchange_code(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, code: str, now: datetime | None = None
) -> GoogleToken:
    r = await http.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": settings.google_redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    if r.status_code != 200:
        raise GoogleError("Google didn't accept the sign-in; try connecting again")
    data = r.json()
    if "calendar.events" not in (data.get("scope") or ""):
        raise GoogleError("Calendar access wasn't granted; tick the calendar box when connecting")
    now = now or datetime.now(UTC)
    row = await s.get(GoogleToken, user_id)
    refresh = data.get("refresh_token")
    if row is None:
        if not refresh:
            raise GoogleError("Google sent no refresh token; disconnect and connect again")
        row = GoogleToken(user_id=user_id, refresh_token=encrypt(refresh))
        s.add(row)
    elif refresh:
        row.refresh_token = encrypt(refresh)
    row.access_token = encrypt(data["access_token"])
    row.token_expiry = now + timedelta(seconds=int(data.get("expires_in", 3600)))
    row.scopes = data.get("scope") or SCOPES
    row.email = _email_from_id_token(data.get("id_token")) or row.email
    row.updated_at = now
    await s.flush()
    return row


async def access_token(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, now: datetime | None = None
) -> str:
    row = await s.get(GoogleToken, user_id)
    if row is None:
        raise GoogleError("Google Calendar isn't connected")
    now = now or datetime.now(UTC)
    if row.token_expiry > now + timedelta(minutes=5):
        return decrypt(row.access_token)
    r = await http.post(
        TOKEN_URL,
        data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": decrypt(row.refresh_token),
            "grant_type": "refresh_token",
        },
    )
    if r.status_code != 200:
        # Revoked from the Google account page, or the refresh token expired.
        raise GoogleError("Google Calendar access has lapsed; reconnect it")
    data = r.json()
    row.access_token = encrypt(data["access_token"])
    row.token_expiry = now + timedelta(seconds=int(data.get("expires_in", 3600)))
    row.updated_at = now
    await s.flush()
    return str(data["access_token"])


async def disconnect(s: AsyncSession, http: httpx.AsyncClient, user_id: int) -> None:
    row = await s.get(GoogleToken, user_id)
    if row is None:
        return
    # Best effort, as in travel-bot: forget the tokens even if Google is unreachable.
    with contextlib.suppress(httpx.HTTPError, GoogleError):
        await http.post(REVOKE_URL, params={"token": decrypt(row.refresh_token)})
    await s.delete(row)
    await s.flush()


# --- Events ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dinner:
    booking_id: str
    name: str
    city: str
    day: date
    at: time
    party: int
    resy_url: str | None = None
    minutes: int = 120


@dataclass(frozen=True)
class Opening:
    """Reservations for ``day`` open at ``opens_at`` (computed from the venue's release rule)."""

    key: str
    name: str
    day: date
    opens_at: datetime
    resy_url: str | None = None


def meal_at(at: time) -> str:
    """Same cut-offs as mealAt in web/src/time.ts."""
    return "Breakfast" if at < time(11) else "Lunch" if at < time(16) else "Dinner"


def event_body(e: Dinner | Opening) -> dict[str, Any]:
    kind: Literal["dinner", "opening"]
    if isinstance(e, Dinner):
        kind = "dinner"
        start = datetime.combine(e.day, e.at, tzinfo=ZoneInfo(TZ))
        end = start + timedelta(minutes=e.minutes)
        people = "person" if e.party == 1 else "people"
        summary = f"{meal_at(e.at)} at {e.name} ({e.party})"
        lines = [f"Table for {e.party} {people} at {e.name}, {e.city}. Booked on Resy."]
        if e.resy_url:
            lines.append(f"Modify or cancel: {e.resy_url}")
        location = f"{e.name}, {e.city}, CA"
        reminders = [{"method": "popup", "minutes": 120}]
        key = e.booking_id
    else:
        kind = "opening"
        if e.opens_at.tzinfo is None:
            raise ValueError("opens_at must include a time zone")
        start = e.opens_at.astimezone(ZoneInfo(TZ))
        end = start + timedelta(minutes=15)
        summary = f"Book {e.name}: {e.day:%a %b} {e.day.day} opens now"
        lines = [f"Resy releases tables for {e.day:%A, %B} {e.day.day} at this time."]
        if e.resy_url:
            lines.append(e.resy_url)
        location = None
        reminders = [{"method": "popup", "minutes": 5}]
        key = e.key
    body: dict[str, Any] = {
        "summary": summary,
        "description": "\n".join(lines) + "\n\nAdded by Resy Booker.",
        "start": {"dateTime": start.isoformat(), "timeZone": TZ},
        "end": {"dateTime": end.isoformat(), "timeZone": TZ},
        "reminders": {"useDefault": False, "overrides": reminders},
        "extendedProperties": {"private": {TAG: key, "kind": kind}},
    }
    if location:
        body["location"] = location
    if e.resy_url:
        body["source"] = {"title": "Resy", "url": e.resy_url}
    return body


async def add_event(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, e: Dinner | Opening
) -> tuple[dict[str, Any], bool]:
    """Create the event, or return the one already made for the same booking. (event, created)"""
    token = await access_token(s, http, user_id)
    headers = {"Authorization": f"Bearer {token}"}
    body = event_body(e)
    key = body["extendedProperties"]["private"][TAG]
    found = await http.get(
        EVENTS_URL,
        headers=headers,
        params={"privateExtendedProperty": f"{TAG}={key}", "maxResults": 1},
    )
    if found.status_code == 200 and found.json().get("items"):
        return found.json()["items"][0], False
    r = await http.post(EVENTS_URL, headers=headers, json=body)
    if r.status_code not in (200, 201):
        raise GoogleError(f"Google Calendar refused the event ({r.status_code})")
    return r.json(), True


async def update_event(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, event_id: str, e: Dinner
) -> bool:
    """Bring an event we made in line with the booking. False: it's no longer on the calendar."""
    token = await access_token(s, http, user_id)
    # Only what a booking can change, so anything edited in Google Calendar itself is kept.
    body = {
        k: v for k, v in event_body(e).items() if k in ("summary", "description", "start", "end")
    }
    r = await http.patch(
        f"{EVENTS_URL}/{event_id}", headers={"Authorization": f"Bearer {token}"}, json=body
    )
    if r.status_code in (404, 410) or (
        r.status_code == 200 and r.json().get("status") == "cancelled"
    ):
        return False
    if r.status_code != 200:
        raise GoogleError(f"Google Calendar couldn't change the event ({r.status_code})")
    return True


async def delete_event(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, event_id: str
) -> None:
    token = await access_token(s, http, user_id)
    r = await http.delete(f"{EVENTS_URL}/{event_id}", headers={"Authorization": f"Bearer {token}"})
    # 404/410: already gone (deleted in Google Calendar itself). That's the outcome we wanted.
    if r.status_code not in (200, 204, 404, 410):
        raise GoogleError(f"Google Calendar couldn't delete the event ({r.status_code})")


@dataclass(frozen=True)
class CalendarItem:
    id: str
    summary: str
    start: str  # RFC 3339 dateTime, or YYYY-MM-DD for all-day
    end: str
    all_day: bool
    location: str | None
    html_link: str | None
    kind: str | None  # "dinner" / "opening" when Resy Booker made it, else None
    busy: bool  # False for events marked "free" (transparent) or invitations you declined


MAX_PAGES = 4  # 1000 events: more than any two-month window needs


def _item(e: dict[str, Any]) -> CalendarItem | None:
    if e.get("status") == "cancelled":
        return None
    start, end = e.get("start") or {}, e.get("end") or {}
    all_day = "date" in start and "dateTime" not in start
    s = start.get("dateTime") or start.get("date")
    if not s:
        return None
    t = end.get("dateTime") or end.get("date") or s
    declined = any(
        a.get("self") and a.get("responseStatus") == "declined" for a in e.get("attendees") or []
    )
    private = (e.get("extendedProperties") or {}).get("private") or {}
    return CalendarItem(
        id=str(e["id"]),
        summary=e.get("summary") or "(busy)",  # events shared as free/busy only have no title
        start=str(s),
        end=str(t),
        all_day=all_day,
        location=e.get("location"),
        html_link=e.get("htmlLink"),
        kind=private.get("kind") if TAG in private else None,
        busy=e.get("transparency") != "transparent" and not declined,
    )


async def list_events(
    s: AsyncSession, http: httpx.AsyncClient, user_id: int, start: datetime, end: datetime
) -> list[CalendarItem]:
    """Events on the user's primary calendar overlapping [start, end), recurring ones expanded."""
    token = await access_token(s, http, user_id)
    params: dict[str, str | int] = {
        "timeMin": start.isoformat(),
        "timeMax": end.isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 250,
    }
    out: list[CalendarItem] = []
    for _ in range(MAX_PAGES):
        r = await http.get(EVENTS_URL, headers={"Authorization": f"Bearer {token}"}, params=params)
        if r.status_code != 200:
            raise GoogleError(f"Google Calendar couldn't list events ({r.status_code})")
        data = r.json()
        out.extend(i for i in map(_item, data.get("items", [])) if i is not None)
        if not data.get("nextPageToken"):
            break
        params["pageToken"] = data["nextPageToken"]
    return out
