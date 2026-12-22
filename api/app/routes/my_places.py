"""Two private lists per person: restaurants they want to try, and ones they've been to.

A restaurant is on one list or the other: going somewhere takes it off "want to try".
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.auth import CurrentUser
from app.infra.models import MyPlace, Venue
from app.routes.deps import Session
from app.routes.venues import VenueOut, venues_out

router = APIRouter(prefix="/my-places", tags=["my places"])

ListName = Literal["want", "been"]


class MyPlaceOut(BaseModel):
    list: ListName
    venue: VenueOut


class PutIn(BaseModel):
    list: ListName


@router.get("")
async def my_places(
    session: Session,
    user: CurrentUser,
    date_: Annotated[date | None, Query(alias="date", description="dining date")] = None,
    time_: Annotated[time | None, Query(alias="time", description="dining time, HH:MM")] = None,
    seats: Annotated[int, Query(ge=1, le=40)] = 2,
) -> list[MyPlaceOut]:
    """Both lists, latest addition first."""
    rows = (
        await session.execute(
            select(MyPlace.list, Venue)
            .join(Venue, Venue.id == MyPlace.venue_id)
            .where(MyPlace.user_id == user.id)
            .order_by(MyPlace.added_at.desc(), Venue.name)
        )
    ).all()
    venues = await venues_out(session, [v for _, v in rows], None, date_, seats, time_)
    return [MyPlaceOut(list=name, venue=v) for (name, _), v in zip(rows, venues, strict=True)]


@router.put("/{venue_id}", status_code=204)
async def put_place(venue_id: uuid.UUID, body: PutIn, session: Session, user: CurrentUser) -> None:
    """Put a restaurant on a list, moving it from the other one."""
    async with session.begin():
        if await session.get(Venue, venue_id) is None:
            raise HTTPException(404, "venue not found")
        now = datetime.now(UTC)
        q = insert(MyPlace).values(user_id=user.id, venue_id=venue_id, list=body.list, added_at=now)
        await session.execute(
            q.on_conflict_do_update(
                index_elements=["user_id", "venue_id"], set_={"list": body.list, "added_at": now}
            )
        )


@router.delete("/{venue_id}", status_code=204)
async def remove_place(venue_id: uuid.UUID, session: Session, user: CurrentUser) -> None:
    async with session.begin():
        await session.execute(
            delete(MyPlace).where(MyPlace.user_id == user.id, MyPlace.venue_id == venue_id)
        )
