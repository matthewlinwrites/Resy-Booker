from app.settings import asyncpg_url


def test_host_urls_become_asyncpg_urls() -> None:
    assert (
        asyncpg_url("postgres://u:p@db.render.com/app")
        == "postgresql+asyncpg://u:p@db.render.com/app"
    )
    assert (
        asyncpg_url("postgresql://u:p@ep-x.neon.tech/app?sslmode=require&channel_binding=require")
        == "postgresql+asyncpg://u:p@ep-x.neon.tech/app?ssl=require"
    )


def test_asyncpg_urls_are_left_alone() -> None:
    url = "postgresql+asyncpg://resy:resy@localhost:5433/resy_booker"
    assert asyncpg_url(url) == url
