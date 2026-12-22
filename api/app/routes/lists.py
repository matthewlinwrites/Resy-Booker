"""Shared lists: places a few people want to try, and who wants which.

Only members can see a list; to anyone else it doesn't exist. People join with an invite link that
works once and lasts a week. Bookings and calendars are never shared through a list.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser
from app.domain.city_centroids import centroid_for
from app.infra.models import ListMember, ListPick, SharedList, User, Venue
from app.routes.deps import Session
from app.routes.venues import TZ_BAY, VenueOut, venues_out

router = APIRouter(prefix="/lists", tags=["lists"])
INVITE_DAYS = 7


class ListIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class MemberOut(BaseModel):
    id: int
    name: str


class PickOut(BaseModel):
    venue_id: uuid.UUID
    user_ids: list[int]


class ListOut(BaseModel):
    id: uuid.UUID
    name: str
    owner_id: int
    members: list[MemberOut]  # in the order they joined
    picks: list[PickOut]


class InviteOut(BaseModel):
    token: str
    expires_at: datetime


class InvitePreview(BaseModel):
    list_name: str
    invited_by: str


def _who(u: User) -> str:
    return u.display_name or u.email


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _outs(session: AsyncSession, lists: list[SharedList]) -> list[ListOut]:
    ids = [x.id for x in lists]
    members: dict[uuid.UUID, list[MemberOut]] = defaultdict(list)
    rows = await session.execute(
        select(ListMember.list_id, User)
        .join(User, User.id == ListMember.user_id)
        .where(ListMember.list_id.in_(ids))
        .order_by(ListMember.created_at, User.id)
    )
    for list_id, u in rows.all():
        members[list_id].append(MemberOut(id=u.id, name=_who(u)))
    picks: dict[uuid.UUID, dict[uuid.UUID, list[int]]] = defaultdict(lambda: defaultdict(list))
    q = select(ListPick).where(ListPick.list_id.in_(ids)).order_by(ListPick.created_at)
    for p in (await session.execute(q)).scalars():
        picks[p.list_id][p.venue_id].append(p.user_id)
    return [
        ListOut(
            id=x.id,
            name=x.name,
            owner_id=x.owner_id,
            members=members[x.id],
            picks=[PickOut(venue_id=v, user_ids=us) for v, us in picks[x.id].items()],
        )
        for x in lists
    ]


async def _mine(session: AsyncSession, user: User, list_id: uuid.UUID) -> SharedList:
    q = (
        select(SharedList)
        .join(ListMember, ListMember.list_id == SharedList.id)
        .where(SharedList.id == list_id, ListMember.user_id == user.id)
    )
    found = (await session.execute(q)).scalar_one_or_none()
    if found is None:  # not a member: "not found", so a list's existence isn't given away
        raise HTTPException(404, "No such list")
    return found


@router.get("")
async def my_lists(session: Session, user: CurrentUser) -> list[ListOut]:
    q = (
        select(SharedList)
        .join(ListMember, ListMember.list_id == SharedList.id)
        .where(ListMember.user_id == user.id)
        .order_by(SharedList.created_at, SharedList.id)
    )
    return await _outs(session, list((await session.execute(q)).scalars()))


@router.post("", status_code=201)
async def create_list(body: ListIn, session: Session, user: CurrentUser) -> ListOut:
    async with session.begin():
        x = SharedList(id=uuid.uuid4(), name=body.name, owner_id=user.id)
        session.add(x)
        await session.flush()
        session.add(ListMember(list_id=x.id, user_id=user.id))
        await session.flush()
        return (await _outs(session, [x]))[0]


@router.delete("/{list_id}", status_code=204)
async def delete_list(list_id: uuid.UUID, session: Session, user: CurrentUser) -> None:
    """Delete it for everyone (owner only)."""
    async with session.begin():
        x = await _mine(session, user, list_id)
        if x.owner_id != user.id:
            raise HTTPException(403, "Only the person who made this list can delete it")
        await session.delete(x)


@router.delete("/{list_id}/members/{user_id}", status_code=204)
async def remove_member(
    list_id: uuid.UUID, user_id: int, session: Session, user: CurrentUser
) -> None:
    """Leave a list, or (its owner) remove someone. Their picks go with them."""
    async with session.begin():
        x = await _mine(session, user, list_id)
        if user_id != user.id and x.owner_id != user.id:
            raise HTTPException(403, "Only the person who made this list can remove someone")
        if user_id == x.owner_id:
            raise HTTPException(409, "You made this list: delete it instead of leaving")
        await session.execute(
            delete(ListMember).where(ListMember.list_id == list_id, ListMember.user_id == user_id)
        )


@router.post("/{list_id}/invite")
async def invite(list_id: uuid.UUID, session: Session, user: CurrentUser) -> InviteOut:
    """A new invite link. It replaces the previous one, works once, and lasts a week."""
    token = secrets.token_urlsafe(24)
    async with session.begin():
        x = await _mine(session, user, list_id)
        x.invite_hash = _hash(token)
        x.invite_expires_at = datetime.now(UTC) + timedelta(days=INVITE_DAYS)
        return InviteOut(token=token, expires_at=x.invite_expires_at)


async def _invited(session: AsyncSession, token: str) -> SharedList:
    q = (
        select(SharedList)
        .where(
            SharedList.invite_hash == _hash(token),
            SharedList.invite_expires_at > datetime.now(UTC),
        )
        .with_for_update()  # two people opening one link: only the first gets in
    )
    x = (await session.execute(q)).scalar_one_or_none()
    if x is None:
        raise HTTPException(
            404, "This invite link has expired or was already used. Ask for a new one."
        )
    return x


@router.get("/invites/{token}")
async def preview_invite(token: str, session: Session, _: CurrentUser) -> InvitePreview:
    async with session.begin():
        x = await _invited(session, token)
        owner = await session.get(User, x.owner_id)
        assert owner is not None  # foreign key
        return InvitePreview(list_name=x.name, invited_by=_who(owner))


@router.post("/invites/{token}")
async def accept_invite(token: str, session: Session, user: CurrentUser) -> ListOut:
    async with session.begin():
        x = await _invited(session, token)
        added = await session.execute(
            insert(ListMember)
            .values(list_id=x.id, user_id=user.id)
            .on_conflict_do_nothing()
            .returning(ListMember.user_id)
        )
        if added.scalar_one_or_none() is not None:  # a member trying their own link keeps it open
            x.invite_hash = x.invite_expires_at = None
        await session.flush()
        return (await _outs(session, [x]))[0]


@router.put("/{list_id}/picks/{venue_id}")
async def pick(
    list_id: uuid.UUID, venue_id: uuid.UUID, session: Session, user: CurrentUser
) -> ListOut:
    async with session.begin():
        x = await _mine(session, user, list_id)
        if await session.get(Venue, venue_id) is None:
            raise HTTPException(404, "venue not found")
        await session.execute(
            insert(ListPick)
            .values(list_id=list_id, venue_id=venue_id, user_id=user.id)
            .on_conflict_do_nothing()
        )
        return (await _outs(session, [x]))[0]


@router.delete("/{list_id}/picks/{venue_id}")
async def unpick(
    list_id: uuid.UUID, venue_id: uuid.UUID, session: Session, user: CurrentUser
) -> ListOut:
    """Take back your own pick; other people's stay."""
    async with session.begin():
        x = await _mine(session, user, list_id)
        await session.execute(
            delete(ListPick).where(
                ListPick.list_id == list_id,
                ListPick.venue_id == venue_id,
                ListPick.user_id == user.id,
            )
        )
        return (await _outs(session, [x]))[0]


@router.get("/{list_id}/venues")
async def list_venues(
    list_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    date_: Annotated[date, Query(alias="date", description="dining date")],
    time_: Annotated[time | None, Query(alias="time")] = None,
    seats: Annotated[int, Query(ge=1, le=40)] = 2,
    near: Annotated[str | None, Query(description="city to measure distance from")] = None,
) -> list[VenueOut]:
    """The places on a list, with the same per-date answers as search results."""
    await _mine(session, user, list_id)
    picked = select(ListPick.venue_id).where(ListPick.list_id == list_id)
    venues = (
        (await session.execute(select(Venue).where(Venue.id.in_(picked)).order_by(Venue.name)))
        .scalars()
        .all()
    )
    origin = centroid_for(near, TZ_BAY) if near else None
    return await venues_out(session, venues, origin, date_, seats, time_)
