from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.auth import AdminUser
from app.infra.models import Job
from app.routes.deps import Session

router = APIRouter(tags=["jobs"])


class JobOut(BaseModel):
    id: int
    kind: str
    status: str
    attempts: int
    payload: dict[str, Any]
    result: dict[str, Any] | None
    last_error: str | None
    created_at: datetime
    finished_at: datetime | None


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: int, session: Session, _: AdminUser) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job
