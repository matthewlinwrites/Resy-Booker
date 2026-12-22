"""Each account connects its own Google Calendar, sees it, and gets opening reminders on it.

Every route acts for the signed-in user only. The OAuth callback can't carry a sign-in (it is
Google redirecting the browser), so the signed, short-lived ``state`` names the user instead.
Dinners reach the calendar through /v1/bookings.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.auth import CurrentUser
from app.infra import google_calendar as gc
from app.infra.models import GoogleToken, User
from app.routes.deps import Session
from app.settings import settings

router = APIRouter(tags=["google"])


async def get_http(request: Request) -> AsyncIterator[httpx.AsyncClient]:
    # Tests put an httpx.MockTransport on app.state; in production this is the real network.
    transport = getattr(request.app.state, "google_transport", None)
    async with httpx.AsyncClient(transport=transport, timeout=15) as client:
        yield client


Http = Annotated[httpx.AsyncClient, Depends(get_http)]


class GoogleStatus(BaseModel):
    configured: bool  # the server has an OAuth client and encryption key
    connected: bool  # this account has connected its calendar
    email: str | None = None  # the Google account connected


class AuthUrl(BaseModel):
    auth_url: str


class OpeningIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    date: date
    opens_at: datetime  # must carry an offset
    resy_url: str | None = Field(default=None, max_length=500)


class EventOut(BaseModel):
    id: str
    html_link: str | None
    created: bool  # False: it was already on the calendar


class CalendarItemOut(BaseModel):
    id: str
    summary: str
    start: str
    end: str
    all_day: bool
    location: str | None
    html_link: str | None
    kind: str | None
    busy: bool


def need_config() -> None:
    if not gc.configured():
        raise HTTPException(
            status_code=503,
            detail="Google Calendar isn't set up on the server (see GOOGLE_* in api/.env)",
        )


async def _status(session: Session, user: User) -> GoogleStatus:
    row = await session.get(GoogleToken, user.id) if gc.configured() else None
    return GoogleStatus(
        configured=gc.configured(), connected=row is not None, email=row.email if row else None
    )


@router.get("/google/status")
async def google_status(session: Session, user: CurrentUser) -> GoogleStatus:
    return await _status(session, user)


@router.get("/google/auth-url")
async def google_auth_url(user: CurrentUser) -> AuthUrl:
    need_config()
    return AuthUrl(auth_url=gc.auth_url(gc.make_state(user.id)))


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    session: Session,
    http: Http,
    state: Annotated[str, Query()],
    code: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    need_config()
    user_id = gc.check_state(state)
    if user_id is None:
        raise HTTPException(status_code=400, detail="sign-in link expired or invalid; try again")
    if error or not code:  # the person pressed Cancel on Google's screen
        return RedirectResponse(f"{settings.web_url}/?google=cancelled")
    try:
        async with session.begin():
            if await session.get(User, user_id) is None:
                raise gc.GoogleError("account no longer exists")
            await gc.exchange_code(session, http, user_id, code)
    except gc.GoogleError:
        return RedirectResponse(f"{settings.web_url}/?google=failed")
    return RedirectResponse(f"{settings.web_url}/?google=connected")


@router.post("/google/disconnect")
async def google_disconnect(session: Session, http: Http, user: CurrentUser) -> GoogleStatus:
    async with session.begin():
        await gc.disconnect(session, http, user.id)
    return await _status(session, user)


@router.post("/calendar/openings")
async def add_opening_reminder(
    body: OpeningIn, session: Session, http: Http, user: CurrentUser
) -> EventOut:
    """A 15-minute event at the moment Resy releases ``date`` (computed from the venue's rule)."""
    need_config()
    if body.opens_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="opens_at needs a time zone offset")
    e = gc.Opening(body.key, body.name, body.date, body.opens_at, body.resy_url)
    try:
        async with session.begin():
            event, created = await gc.add_event(session, http, user.id, e)
    except gc.GoogleError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    return EventOut(id=event["id"], html_link=event.get("htmlLink"), created=created)


@router.get("/calendar/events")
async def list_calendar_events(
    session: Session,
    http: Http,
    user: CurrentUser,
    start: Annotated[datetime, Query(description="RFC 3339, with offset")],
    end: Annotated[datetime, Query(description="RFC 3339, with offset")],
) -> list[CalendarItemOut]:
    need_config()
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(status_code=422, detail="start and end need a time zone offset")
    if not timedelta(0) < end - start <= timedelta(days=62):
        raise HTTPException(status_code=422, detail="end must be after start, at most 62 days")
    try:
        async with session.begin():
            items = await gc.list_events(session, http, user.id, start, end)
    except gc.GoogleError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    return [CalendarItemOut(**vars(i)) for i in items]


@router.delete("/calendar/events/{event_id}")
async def delete_calendar_event(
    event_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{5,1024}$")],
    session: Session,
    http: Http,
    user: CurrentUser,
) -> dict[str, str]:
    need_config()
    try:
        async with session.begin():
            await gc.delete_event(session, http, user.id, event_id)
    except gc.GoogleError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    return {"status": "deleted"}
