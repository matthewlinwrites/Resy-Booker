"""Register, sign in, and who am I: the same three endpoints as ~/travel-bot."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.auth import (
    CurrentUser,
    create_access_token,
    email_allowed,
    hash_password,
    is_admin,
    verify_password,
)
from app.infra.models import GoogleToken, User
from app.routes.deps import Session

router = APIRouter(prefix="/auth", tags=["auth"])
# Checked against when the email is unknown, so both failures take as long as each other.
_DUMMY_HASH = hash_password("not-a-real-password")


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)  # bcrypt reads at most 72 bytes
    display_name: str = Field(default="", max_length=60)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str
    google_calendar_connected: bool
    is_admin: bool


class AuthOut(BaseModel):
    token: str
    user: UserOut


async def user_out(session: Session, user: User) -> UserOut:
    connected = await session.get(GoogleToken, user.id) is not None
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        google_calendar_connected=connected,
        is_admin=is_admin(user),
    )


async def _by_email(session: Session, email: str) -> User | None:
    q = select(User).where(func.lower(User.email) == email.lower())
    return (await session.execute(q)).scalar_one_or_none()


@router.post("/register", status_code=201)
async def register(body: RegisterIn, session: Session) -> AuthOut:
    if not email_allowed(body.email):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This email can't create an account here")
    async with session.begin():
        if await _by_email(session, body.email):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email already registered")
        user = User(
            email=body.email.lower(),
            hashed_password=hash_password(body.password),
            display_name=body.display_name.strip(),
        )
        session.add(user)
        await session.flush()
        out = AuthOut(token=create_access_token(user.id), user=await user_out(session, user))
    return out


@router.post("/login")
async def login(body: LoginIn, session: Session) -> AuthOut:
    user = await _by_email(session, body.email)
    # Same answer for an unknown email and a wrong password: don't reveal who has an account.
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    return AuthOut(token=create_access_token(user.id), user=await user_out(session, user))


@router.get("/me")
async def me(user: CurrentUser, session: Session) -> UserOut:
    return await user_out(session, user)
