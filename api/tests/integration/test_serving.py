"""Production serving: the API hands out the built web app, and API routes still win."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.main import create_app
from app.settings import settings


async def test_api_serves_the_built_web_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>Resy Booker</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(settings, "web_dist", str(tmp_path))
    monkeypatch.setattr(settings, "api_docs", False)
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        page = await c.get("/")
        assert page.status_code == 200 and "Resy Booker" in page.text
        assert (await c.get("/assets/app.js")).text == "console.log(1)"
        assert (await c.get("/healthz")).json() == {"status": "ok"}
        assert (await c.get("/v1/regions")).headers["content-type"].startswith("application/json")
        assert (await c.get("/docs")).status_code == 404  # no API docs in production


def test_refuses_to_start_without_a_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "web_dist", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="make web-build"):
        create_app()
