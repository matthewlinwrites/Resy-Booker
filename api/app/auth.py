"""Accounts, as in ~/travel-bot: bcrypt password hashes and a signed (HS256) bearer token.

The token carries only the user's id and an expiry. Every request that touches someone's own
data (bookings, Google Calendar) resolves it to a User; nothing is shared between
accounts except the lists someone invites another person to (routes/lists.py).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.infra.models import User
from app.routes.deps import Session
from app.settings import settings

ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


def _secret() -> str:
    if not settings.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sign-in isn't set up on the server (JWT_SECRET in api/.env)",
        )
    return settings.jwt_secret


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_access_token(user_id: int, now: datetime | None = None) -> str:
    exp = (now or datetime.now(UTC)) + timedelta(hours=settings.access_token_hours)
    return jwt.encode({"sub": str(user_id), "exp": exp}, _secret(), algorithm=ALGORITHM)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise _unauthorized("Sign in first")
    try:
        payload = jwt.decode(credentials.credentials, _secret(), algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise _unauthorized("Your session expired. Sign in again.") from e
    # Its own short transaction, so the route can begin one of its own afterwards. Sessions don't
    # expire objects on commit, so the user stays readable.
    async with session.begin():
        user = await session.get(User, user_id)
    if user is None:
        raise _unauthorized("Your session expired. Sign in again.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def _emails(setting: str) -> set[str]:
    return {e.strip().lower() for e in setting.split(",") if e.strip()}


def email_allowed(email: str) -> bool:
    allowed = _emails(settings.allowed_emails)
    return not allowed or email.lower() in allowed


def is_admin(user: User) -> bool:
    return user.email.lower() in _emails(settings.admin_emails)


async def get_admin(user: CurrentUser) -> User:
    if not is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
