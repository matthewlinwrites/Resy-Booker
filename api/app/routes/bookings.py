"""Tables people booked on Resy and told us about. Each account sees and changes only its own.

When the account has connected Google Calendar, saving a booking puts the dinner on it and
removing the booking takes it off. A calendar failure never loses the booking: it is saved, and
the answer says what went wrong so the person can retry with POST /bookings/{id}/calendar.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth import CurrentUser
from app.infra import google_calendar as gc
from app.infra.models import Booking, GoogleToken, Venue
from app.routes.deps import Session
from app.routes.google import Http

router = APIRouter(prefix="/bookings", tags=["bookings"])
TZ = ZoneInfo("America/Los_Angeles")


class BookingIn(BaseModel):
    # Optional so bookings saved in a browser before accounts existed keep their id when moved
    # here; sending the same id twice returns the booking already saved.
    id: uuid.UUID | None = None
    venue_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    date: date
    time: time
    party: int = Field(ge=1, le=40)
    resy_url: str | None = Field(default=None, max_length=500)
    add_to_calendar: bool = True


class BookingChange(BaseModel):
    date: date
    time: time
    party: int = Field(ge=1, le=40)


class BookingOut(BaseModel):
    id: uuid.UUID
    venue_id: uuid.UUID | None
    name: str
    city: str
    date: date
    time: str  # HH:MM
    party: int
    resy_url: str | None
    google_event_id: str | None
    google_link: str | None
    calendar_error: str | None = None  # set when the calendar step failed this time


def _out(b: Booking, calendar_error: str | None = None) -> BookingOut:
    return BookingOut(
        id=b.id,
        venue_id=b.venue_id,
        name=b.name,
        city=b.city,
        date=b.day,
        time=b.at.strftime("%H:%M"),
        party=b.party,
        resy_url=b.resy_url,
        google_event_id=b.google_event_id,
        google_link=b.google_link,
        calendar_error=calendar_error,
    )


async def _mine(session: Session, user_id: int, booking_id: uuid.UUID) -> Booking:
    b = await session.get(Booking, booking_id)
    if b is None or b.user_id != user_id:  # someone else's booking is "not found", not "forbidden"
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such booking")
    return b


def _dinner(b: Booking) -> gc.Dinner:
    return gc.Dinner(str(b.id), b.name, b.city, b.day, b.at, b.party, b.resy_url)


async def _to_calendar(session: Session, http: Http, b: Booking) -> str | None:
    """Put the dinner on the owner's calendar if connected. Returns an error message or None."""
    if b.google_event_id or not gc.configured():
        return None
    if await session.get(GoogleToken, b.user_id) is None:
        return None
    try:
        event, _ = await gc.add_event(session, http, b.user_id, _dinner(b))
    except gc.GoogleError as err:
        return str(err)
    b.google_event_id, b.google_link = event["id"], event.get("htmlLink")
    return None


@router.get("")
async def list_bookings(
    session: Session,
    user: CurrentUser,
    upcoming: Annotated[bool, Query(description="only today and later (Pacific)")] = True,
) -> list[BookingOut]:
    q = select(Booking).where(Booking.user_id == user.id)
    if upcoming:
        q = q.where(Booking.day >= datetime.now(TZ).date())
    rows = (await session.execute(q.order_by(Booking.day, Booking.at))).scalars()
    return [_out(b) for b in rows]


@router.post("", status_code=201)
async def save_booking(
    body: BookingIn, session: Session, http: Http, user: CurrentUser
) -> BookingOut:
    async with session.begin():
        if body.id is not None:
            existing = await session.get(Booking, body.id)
            if existing is not None:
                if existing.user_id != user.id:
                    raise HTTPException(status.HTTP_409_CONFLICT, "Booking id already used")
                return _out(existing)
        venue_id = body.venue_id
        if venue_id is not None and await session.get(Venue, venue_id) is None:
            venue_id = None  # the venue was removed since; keep the booking anyway
        b = Booking(
            id=body.id or uuid.uuid4(),
            user_id=user.id,
            venue_id=venue_id,
            name=body.name.strip(),
            city=body.city.strip(),
            day=body.date,
            at=body.time.replace(second=0, microsecond=0, tzinfo=None),
            party=body.party,
            resy_url=body.resy_url,
        )
        session.add(b)
        await session.flush()
        err = await _to_calendar(session, http, b) if body.add_to_calendar else None
        return _out(b, err)


@router.post("/{booking_id}/calendar")
async def add_booking_to_calendar(
    booking_id: uuid.UUID, session: Session, http: Http, user: CurrentUser
) -> BookingOut:
    async with session.begin():
        b = await _mine(session, user.id, booking_id)
        if await session.get(GoogleToken, user.id) is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Connect Google Calendar first")
        err = await _to_calendar(session, http, b)
        if err:
            raise HTTPException(status.HTTP_409_CONFLICT, err)
        return _out(b)


@router.patch("/{booking_id}")
async def change_booking(
    booking_id: uuid.UUID, body: BookingChange, session: Session, http: Http, user: CurrentUser
) -> BookingOut:
    """Change our record and its calendar event. The reservation itself lives on Resy."""
    calendar_error = None
    async with session.begin():
        b = await _mine(session, user.id, booking_id)
        b.day = body.date
        b.at = body.time.replace(second=0, microsecond=0, tzinfo=None)
        b.party = body.party
        if b.google_event_id and await session.get(GoogleToken, user.id) is not None:
            try:
                if not await gc.update_event(session, http, user.id, b.google_event_id, _dinner(b)):
                    b.google_event_id = b.google_link = None  # so it can be added again
                    calendar_error = "Saved here. It's no longer on your Google Calendar."
            except gc.GoogleError as err:
                calendar_error = f"Saved here, but not on Google Calendar: {err}"
        return _out(b, calendar_error)


@router.delete("/{booking_id}")
async def delete_booking(
    booking_id: uuid.UUID, session: Session, http: Http, user: CurrentUser
) -> dict[str, str | None]:
    calendar_error = None
    async with session.begin():
        b = await _mine(session, user.id, booking_id)
        if b.google_event_id and await session.get(GoogleToken, user.id) is not None:
            try:
                await gc.delete_event(session, http, user.id, b.google_event_id)
            except gc.GoogleError as err:
                calendar_error = f"Removed here, but not from Google Calendar: {err}"
        await session.delete(b)
    return {"status": "deleted", "calendar_error": calendar_error}
