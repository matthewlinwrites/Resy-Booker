from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://resy:resy@localhost:5433/resy_booker"
    log_level: str = "INFO"
    log_json: bool = False

    # Write endpoints (manual claims, review actions) require this header value.
    # Local development key only; set a real secret in any shared deployment.
    reviewer_key: str = "dev-reviewer-key"

    # Worker / queue
    worker_poll_seconds: float = 1.0
    job_visibility_timeout_seconds: int = 300
    job_max_attempts: int = 5

    # Venue matching thresholds (RapidFuzz scores, 0-100)
    match_auto_threshold: float = 92.0
    match_review_threshold: float = 75.0

    # Geographic scope. Imports skip rows outside these regions; the UI offers them as a filter.
    # Comma-separated keys from app.domain.regions.REGIONS, or "all" for no restriction.
    region: str = "sf_south_bay"

    # Geocoding. Nominatim's usage policy requires an identifying User-Agent with contact info,
    # so the Nominatim geocoder refuses to run unless this is set.
    geocoder_contact: str | None = None


settings = Settings()
