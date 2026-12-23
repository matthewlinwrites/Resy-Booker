from __future__ import annotations

import base64
import json
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet

from app.infra import google_calendar as gc
from app.settings import settings

LA = ZoneInfo("America/Los_Angeles")


@pytest.fixture(autouse=True)
def google_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "secret")
    monkeypatch.setattr(settings, "google_token_encryption_key", Fernet.generate_key().decode())


def test_tokens_round_trip_and_are_not_stored_in_clear() -> None:
    c = gc.encrypt("ya29.token")
    assert "ya29" not in c and gc.decrypt(c) == "ya29.token"


def test_a_token_from_another_key_is_a_reconnect_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = gc.encrypt("x")
    monkeypatch.setattr(settings, "google_token_encryption_key", Fernet.generate_key().decode())
    with pytest.raises(gc.GoogleError, match="reconnect"):
        gc.decrypt(c)


def test_state_names_the_user_is_signed_and_expires() -> None:
    s = gc.make_state(7, now=1000)
    assert gc.check_state(s, now=1000 + 60) == 7
    assert gc.check_state(s, now=1000 + gc.STATE_TTL_SECONDS + 1) is None
    uid, nonce, exp, sig = s.split(".")
    assert gc.check_state(f"8.{nonce}.{exp}.{sig}", now=1000) is None  # someone else's id
    assert gc.check_state(f"{uid}.{nonce}.{int(exp) + 9999}.{sig}", now=1000) is None
    assert gc.check_state("garbage", now=1000) is None


def test_auth_url_asks_only_for_calendar_events_offline() -> None:
    url = gc.auth_url("st")
    assert "calendar.events" in url and "auth%2Fcalendar+" not in url
    assert "access_type=offline" in url and "prompt=consent" in url and "state=st" in url


def test_email_read_from_id_token() -> None:
    claims = base64.urlsafe_b64encode(json.dumps({"email": "a@b.co"}).encode()).decode().rstrip("=")
    assert gc._email_from_id_token(f"h.{claims}.sig") == "a@b.co"
    assert gc._email_from_id_token("nope") is None and gc._email_from_id_token(None) is None


def test_dinner_event_uses_the_booked_time_in_pacific() -> None:
    body = gc.event_body(
        gc.Dinner(
            "b1",
            "Penny Roma",
            "San Francisco",
            date(2027, 1, 8),
            time(19, 30),
            2,
            "https://resy.com/x",
        )
    )
    assert body["summary"] == "Dinner at Penny Roma (2)"
    assert body["start"] == {
        "dateTime": "2027-01-08T19:30:00-08:00",
        "timeZone": "America/Los_Angeles",
    }
    assert body["end"]["dateTime"] == "2027-01-08T21:30:00-08:00"
    assert body["location"] == "Penny Roma, San Francisco, CA"
    assert "Modify or cancel: https://resy.com/x" in body["description"]
    assert body["extendedProperties"]["private"] == {gc.TAG: "b1", "kind": "dinner"}


def test_dinner_in_summer_uses_daylight_time() -> None:
    body = gc.event_body(gc.Dinner("b2", "Nari", "San Francisco", date(2027, 7, 2), time(18, 0), 1))
    assert body["start"]["dateTime"] == "2027-07-02T18:00:00-07:00"
    assert "Table for 1 person" in body["description"] and "source" not in body


def test_opening_reminder_starts_at_the_release_instant() -> None:
    opens = datetime(2026, 12, 23, 22, 0, tzinfo=LA)
    body = gc.event_body(
        gc.Opening("lyc-2027-01-22", "Liholiho Yacht Club", date(2027, 1, 22), opens)
    )
    assert body["summary"] == "Book Liholiho Yacht Club: Fri Jan 22 opens now"
    assert body["start"]["dateTime"] == "2026-12-23T22:00:00-08:00"
    assert body["end"]["dateTime"] == "2026-12-23T22:15:00-08:00"
    assert body["extendedProperties"]["private"]["kind"] == "opening"


def test_opening_without_a_time_zone_is_refused() -> None:
    with pytest.raises(ValueError):
        gc.event_body(gc.Opening("k", "X", date(2027, 1, 1), datetime(2026, 12, 23, 22, 0)))


@pytest.mark.parametrize(
    ("at", "meal"),
    [("09:30", "Breakfast"), ("10:59", "Breakfast"), ("11:00", "Lunch"), ("15:30", "Lunch")]
    + [("16:00", "Dinner"), ("21:30", "Dinner")],
)
def test_meal_follows_the_time(at: str, meal: str) -> None:
    assert gc.meal_at(time.fromisoformat(at)) == meal
