from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]


def require_reviewer(x_reviewer_key: Annotated[str | None, Header()] = None) -> str:
    if x_reviewer_key != settings.reviewer_key:
        raise HTTPException(status_code=401, detail="missing or invalid X-Reviewer-Key")
    return "reviewer"


Reviewer = Annotated[str, Depends(require_reviewer)]
