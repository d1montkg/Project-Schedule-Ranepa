import datetime as dt

import pytest
import requests

import sync
from tests.fakes import FakeResponse, MOSCOW, install_site, make_disc, make_schedule

FUTURE = dt.datetime(2026, 12, 3, 10, 0)
NOW = dt.datetime(2026, 12, 2, 15, 30, tzinfo=MOSCOW)


def test_window_starts_on_monday_and_covers_28_days():
    start, end = sync.get_window(NOW)

    assert start == dt.datetime(2026, 11, 30, 0, 0, tzinfo=MOSCOW)
    assert end - start == dt.timedelta(days=28)


def test_window_on_monday_starts_the_same_day():
    start, _ = sync.get_window(dt.datetime(2026, 11, 30, 23, 59, tzinfo=MOSCOW))

    assert start == dt.datetime(2026, 11, 30, 0, 0, tzinfo=MOSCOW)


def test_window_on_sunday_starts_on_previous_monday():
    start, _ = sync.get_window(dt.datetime(2026, 12, 6, 8, 0, tzinfo=MOSCOW))

    assert start == dt.datetime(2026, 11, 30, 0, 0, tzinfo=MOSCOW)


def test_parse_lessons_maps_fields_and_normalizes_empty_values():
    disc = make_disc(FUTURE, room=None, lecturer=None)

    lessons = sync.parse_lessons(make_schedule(disc))

    assert lessons == [{
        "uid_disc": "d1",
        "uid_status": "s1",
        "summary": "Math",
        "room": "",
        "lecturer": "",
        "type": "Lecture",
        "start": dt.datetime(2026, 12, 3, 10, 0, tzinfo=MOSCOW),
        "end": dt.datetime(2026, 12, 3, 11, 30, tzinfo=MOSCOW),
    }]


def test_parse_lessons_of_empty_schedule_is_empty_list():
    assert sync.parse_lessons(make_schedule()) == []


def test_parse_schedule_builds_calendar_event_with_private_properties():
    events = sync.parse_schedule(make_schedule(make_disc(FUTURE)), True, [5, 15])

    assert len(events) == 1
    event = events[0]
    assert event["summary"] == "Math"
    assert event["location"] == "101"
    assert event["start"]["dateTime"] == "2026-12-03T10:00:00+03:00"
    assert event["start"]["timeZone"] == "Europe/Moscow"
    assert event["reminders"]["overrides"] == [
        {"method": "popup", "minutes": 5},
        {"method": "popup", "minutes": 15},
    ]
    assert event["extendedProperties"]["private"] == {
        "uid_disc": "d1",
        "uid_status": "s1",
        "uid_room": "r1",
        "uid_type": "t1",
        "uid_lecturer": "l1",
        "reminders": "5,15",
        "color": "",
    }


def test_parse_schedule_with_disabled_reminders():
    event = sync.parse_schedule(make_schedule(make_disc(FUTURE)), False, [5])[0]

    assert event["reminders"] == {"useDefault": False, "overrides": []}
    assert event["extendedProperties"]["private"]["reminders"] == "off"


def test_event_key_combines_start_and_uid_disc():
    event = sync.parse_schedule(make_schedule(make_disc(FUTURE)), True, [5])[0]

    assert sync.get_event_key(event) == "2026-12-03T10:00:00+03:00_d1"


def test_check_json_rejects_html():
    with pytest.raises(sync.ScheduleError):
        sync.check_json(FakeResponse("<html></html>", "text/html"))


def test_check_json_returns_payload():
    assert sync.check_json(FakeResponse({"a": 1})) == {"a": 1}


def test_group_filters_skip_groups_without_uid(monkeypatch):
    payload = {"items": [{
        "uid_org": "org",
        "edu_group": [
            {"uid_edu_group": "g1"},
            {"uid_edu_group": None},
            {"uid_edu_group": "g2"},
        ],
    }]}
    monkeypatch.setattr(sync.requests, "get", lambda *a, **k: FakeResponse(payload))

    assert sync.get_group_filters({}) == (["g1", "g2"], "org")


@pytest.mark.parametrize("payload", [
    {"items": []},
    {"items": [{"uid_org": "org", "edu_group": []}]},
    {"items": [{"edu_group": [{"uid_edu_group": "g1"}]}]},
])
def test_group_filters_reject_incomplete_answers(monkeypatch, payload):
    monkeypatch.setattr(sync.requests, "get", lambda *a, **k: FakeResponse(payload))

    with pytest.raises(sync.ScheduleError):
        sync.get_group_filters({})


def test_group_filters_network_failure(monkeypatch):
    def broken(*args, **kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(sync.requests, "get", broken)

    with pytest.raises(sync.NetworkError):
        sync.get_group_filters({})


def test_get_schedule_returns_empty_schedule_without_error(monkeypatch):
    install_site(monkeypatch, make_schedule())
    start, end = sync.get_window(NOW)

    assert sync.get_schedule(start, end, "login", "password") == {"days": []}


def test_get_schedule_requires_days_field(monkeypatch):
    install_site(monkeypatch, {"unexpected": True})
    start, end = sync.get_window(NOW)

    with pytest.raises(sync.ScheduleError):
        sync.get_schedule(start, end, "login", "password")


@pytest.mark.parametrize("mode", ["captcha_login", "captcha_schedule"])
def test_get_schedule_treats_captcha_as_error(monkeypatch, mode):
    install_site(monkeypatch, make_schedule(), mode)
    start, end = sync.get_window(NOW)

    with pytest.raises(sync.ScheduleError):
        sync.get_schedule(start, end, "login", "password")


def test_get_schedule_maps_401_to_bad_credentials(monkeypatch):
    install_site(monkeypatch, make_schedule(), "bad_credentials")
    start, end = sync.get_window(NOW)

    with pytest.raises(sync.BadCredentials):
        sync.get_schedule(start, end, "login", "password")


def test_parse_schedule_marks_sdo_lesson_with_color():
    schedule = make_schedule(make_disc(FUTURE))
    schedule["days"][0]["discs"][0]["room"] = "СДО - СДО / дистанционно"

    event = sync.parse_schedule(schedule, True, [5], "6")[0]

    assert event["colorId"] == "6"
    assert event["extendedProperties"]["private"]["color"] == "6"


def test_parse_schedule_does_not_color_regular_lesson():
    event = sync.parse_schedule(make_schedule(make_disc(FUTURE)), True, [5], "6")[0]

    assert "colorId" not in event
    assert event["extendedProperties"]["private"]["color"] == ""