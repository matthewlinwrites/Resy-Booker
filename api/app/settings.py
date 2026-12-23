from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def asyncpg_url(url: str) -> str:
    """Accept a database URL as hosts hand it out and make it one asyncpg understands.

    Render, Neon and Supabase give ``postgres://`` or ``postgresql://`` with libpq options
    (``sslmode=require``, ``channel_binding=require``); asyncpg wants ``postgresql+asyncpg://``
    and ``ssl=require``, and rejects the libpq-only options.
    """
    parts = urlsplit(url)
    if parts.scheme in ("postgres", "postgresql"):
        parts = parts._replace(scheme="postgresql+asyncpg")
    query = []
    for k, v in parse_qsl(parts.query):
        if k == "sslmode":
            query.append(("ssl", v))
        elif k != "channel_binding":
            query.append((k, v))
    return urlunsplit(parts._replace(query=urlencode(query)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://resy:resy@localhost:5433/resy_booker"

    @field_validator("database_url")
    @classmethod
    def _asyncpg(cls, v: str) -> str:
        return asyncpg_url(v)

    log_level: str = "INFO"
    log_json: bool = False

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

    # Google Calendar (optional). Create an OAuth client of type "Web application" in Google Cloud
    # and add google_redirect_uri as an authorized redirect URI. The encryption key is a Fernet key:
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/v1/google/callback"
    google_token_encryption_key: str = ""
    # Where the browser goes back to after connecting. Must match the port in web/vite.config.ts.
    web_url: str = "http://localhost:5174"

    # Accounts (as in ~/travel-bot): email + password, bcrypt, a signed token valid 24 hours.
    # jwt_secret must be set for sign-in to work; any long random string.
    jwt_secret: str = ""
    access_token_hours: int = 24
    # Who may create an account: comma-separated emails. Empty lets anyone register, which is
    # only sensible on localhost.
    allowed_emails: str = ""
    # Who approves suggested restaurants: comma-separated account emails. Empty means nobody can.
    # Emails aren't verified at sign-up, so register these accounts before sharing the site.
    admin_emails: str = ""
    # Production: serve the built web app (web/dist) from the API itself, so the site and the API
    # share one address behind the tunnel. Empty in dev, where Vite serves the page.
    web_dist: str = ""
    # The interactive API docs (/docs, /openapi.json). Off in production.
    api_docs: bool = True
    # Failed sign-ins allowed per email in 15 minutes before it answers 429.
    login_attempts: int = 10


settings = Settings()
