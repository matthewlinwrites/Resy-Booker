from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.domain.regions import get_regions
from app.routes.deps import Session
from app.settings import settings
from app.stats import compute_stats

router = APIRouter(tags=["stats"])


class RegionOut(BaseModel):
    key: str
    label: str
    bbox: tuple[float, float, float, float]  # min_lng, min_lat, max_lng, max_lat


class ScopeOut(BaseModel):
    restricted: bool
    regions: list[RegionOut]


@router.get("/stats")
async def stats(session: Session) -> dict[str, Any]:
    return await compute_stats(session)


@router.get("/regions", response_model=ScopeOut)
async def regions() -> ScopeOut:
    """The geographic regions this deployment is limited to (settings.region)."""
    active = get_regions(settings.region)
    return ScopeOut(
        restricted=active is not None,
        regions=[RegionOut(key=r.key, label=r.label, bbox=r.bbox) for r in active or []],
    )
