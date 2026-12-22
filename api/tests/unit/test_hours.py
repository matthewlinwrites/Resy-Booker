from datetime import date, time

from app.domain.hours import holiday, open_on, parse

ADACHI = {"osm": "We-Fr 11:30-13:45,17:30-21:00; Sa-Su 17:00-21:00; Mo-Tu off"}


def test_adachi_closed_mon_tue_like_resy_shows() -> None:
    # Resy greyed out Mon 21, Tue 22, Mon 28, Tue 29 Dec 2026.
    for d in (21, 22, 28, 29):
        assert open_on(ADACHI, date(2026, 12, d)).state == "closed"
    for d in (23, 24, 26, 27, 30, 31):
        assert open_on(ADACHI, date(2026, 12, d)).state in ("open", "unknown")


def test_christmas_is_never_claimed_open() -> None:
    r = open_on(ADACHI, date(2026, 12, 25))
    assert r.state == "unknown" and r.holiday == "Christmas Day"
    assert "usually" in r.reason


def test_time_of_day() -> None:
    wed = date(2026, 12, 23)
    assert open_on(ADACHI, wed, time(19, 0)).at_time is True
    assert open_on(ADACHI, wed, time(15, 0)).at_time is False
    assert open_on(ADACHI, wed).hours == "11:30 AM–1:45 PM, 5:30 PM–9 PM"


def test_later_rules_override_and_wrapping_ranges() -> None:
    h = parse("Mo-Su 17:00-22:00; Tu off")
    assert h is not None and h.week[1] == [] and h.week[0] == [(1020, 1320)]
    h = parse("We-Mo 17:00-21:00")
    assert h is not None and h.week[1] == [] and h.week[0] == [(1020, 1260)]
    h = parse("Fr, Sa 17:00-02:00")
    assert h is not None and h.week[4] == [(1020, 1560)]


def test_days_without_times_and_unparseable() -> None:
    h = parse("We; Th; Fr; Sa")
    assert h is not None and h.week[2] is None and h.week[0] == []
    assert parse("sunrise-sunset") is None
    on_request = {"osm": "Mo-Fr 10:00-12:00 open on request"}
    assert open_on(on_request, date(2026, 12, 23)).state == "unknown"


def test_ph_off_and_closed_dates() -> None:
    v = {"osm": "Mo-Su 17:00-22:00; PH off", "closed_dates": ["2026-12-26"]}
    assert open_on(v, date(2026, 12, 25)).state == "closed"
    assert open_on(v, date(2026, 12, 26)).state == "closed"
    assert open_on(v, date(2026, 12, 27)).state == "open"


def test_holidays() -> None:
    assert holiday(date(2026, 11, 26)) == "Thanksgiving"
    assert holiday(date(2026, 5, 25)) == "Memorial Day"
    assert holiday(date(2026, 9, 7)) == "Labor Day"
    assert holiday(date(2026, 12, 23)) is None


# Formats used by the 2026-12-22 site checks (data/site_checks/2026-12-22.json).
TUE, FRI, SAT, SUN = date(2026, 12, 22), date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 20)


def test_midnight_close_written_as_24_00() -> None:
    h = {"osm": "Su-Th 16:00-24:00; Fr-Sa 16:00-01:00"}
    assert open_on(h, TUE, time(23, 30)).at_time is True
    assert open_on(h, TUE, time(15, 59)).at_time is False


def test_close_past_midnight_counts_for_the_evening() -> None:
    arcana = {"osm": "We 16:00-22:00; Fr 16:00-01:30; Sa 14:00-01:30; Mo-Tu off"}
    assert open_on(arcana, FRI, time(23, 45)).at_time is True
    assert open_on(arcana, TUE).state == "closed"


def test_wrapping_day_range_and_day_lists() -> None:
    danko = {"osm": "Th-Mo 17:00-22:00; Tu-We off"}  # Thursday through Monday
    assert open_on(danko, SUN, time(19, 0)).at_time is True
    assert open_on(danko, TUE, time(19, 0)).state == "closed"
    barberio = {"osm": "Su,Mo,Th 17:30-21:00; Fr-Sa 17:30-21:30; Tu-We off"}
    assert open_on(barberio, SUN, time(20, 30)).at_time is True
    assert open_on(barberio, SAT, time(21, 15)).at_time is True
    assert open_on(barberio, TUE).state == "closed"


def test_lunch_and_dinner_spans_leave_a_gap() -> None:
    dragon_well = {"osm": "We-Su 11:30-15:00,17:00-22:00; Mo-Tu off"}
    assert open_on(dragon_well, SAT, time(12, 0)).at_time is True
    assert open_on(dragon_well, SAT, time(16, 0)).at_time is False
    assert open_on(dragon_well, SAT, time(19, 0)).at_time is True
