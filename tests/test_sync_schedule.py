import datetime as dt

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

import sync
from fakes import FakeCalendar, MOSCOW, make_disc, make_schedule

NOW = dt.datetime(2026, 12, 2, 12, 0, tzinfo=MOSCOW)
FUTURE = dt.datetime(2026, 12, 3, 10, 0)
PAST = dt.datetime(2026, 11, 30, 10, 0)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(sync.time, "sleep", lambda seconds: None)


def http_error(status):
    resp = httplib2.Response({"status": str(status)})
    return HttpError(resp, b'{"error": {"message": "boom"}}')


def seed(calendar, schedule, minutes=(5,)):
    for event in sync.parse_schedule(schedule, True, list(minutes)):
        calendar.add_event(event)


def do_sync(calendar, schedule, minutes=(5,)):
    start, end = sync.get_window(NOW)
    existing = sync.read_events(calendar, "cal", start, end)
    return sync.sync_schedule(
        calendar, "cal", existing, schedule, NOW, True, list(minutes)
    )


def test_new_lesson_is_inserted(calendar):
    errors = do_sync(calendar, make_schedule(make_disc(FUTURE)))

    assert errors == []
    assert calendar.kinds() == ["insert"]
    assert len(calendar.events_by_id) == 1


def test_unchanged_lesson_causes_no_requests(calendar):
    schedule = make_schedule(make_disc(FUTURE))
    seed(calendar, schedule)

    errors = do_sync(calendar, schedule)

    assert errors == []
    assert calendar.kinds() == []


def test_changed_room_is_patched_in_place(calendar):
    seed(calendar, make_schedule(make_disc(FUTURE, room="101", uid_room="r1")))

    errors = do_sync(calendar, make_schedule(make_disc(FUTURE, room="202", uid_room="r2")))

    assert errors == []
    assert calendar.kinds() == ["patch"]
    event = next(iter(calendar.events_by_id.values()))
    assert event["location"] == "202"
    assert event["extendedProperties"]["private"]["uid_room"] == "r2"


@pytest.mark.parametrize("field, value", [
    ("uid_status", "s2"),
    ("uid_room", "r2"),
    ("uid_type", "t2"),
    ("uid_lecturer", "l2"),
])
def test_any_changed_uid_triggers_patch(calendar, field, value):
    seed(calendar, make_schedule(make_disc(FUTURE)))

    do_sync(calendar, make_schedule(make_disc(FUTURE, **{field: value})))

    assert calendar.kinds() == ["patch"]


def test_changed_reminders_trigger_patch(calendar):
    schedule = make_schedule(make_disc(FUTURE))
    seed(calendar, schedule, minutes=(5,))

    do_sync(calendar, schedule, minutes=(10,))

    assert calendar.kinds() == ["patch"]
    event = next(iter(calendar.events_by_id.values()))
    assert event["reminders"]["overrides"] == [{"method": "popup", "minutes": 10}]


def test_past_lesson_is_never_patched(calendar):
    seed(calendar, make_schedule(make_disc(PAST, uid_room="r1")))

    do_sync(calendar, make_schedule(make_disc(PAST, uid_room="r2")))

    assert calendar.kinds() == []


def test_future_lesson_missing_from_schedule_is_deleted(calendar):
    seed(calendar, make_schedule(make_disc(FUTURE)))

    do_sync(calendar, make_schedule())

    assert calendar.kinds() == ["delete"]
    assert calendar.events_by_id == {}


def test_past_lesson_missing_from_schedule_is_kept(calendar):
    seed(calendar, make_schedule(make_disc(PAST)))

    do_sync(calendar, make_schedule())

    assert calendar.kinds() == []
    assert len(calendar.events_by_id) == 1


def test_moved_lesson_is_deleted_and_inserted(calendar):
    seed(calendar, make_schedule(make_disc(FUTURE)))

    do_sync(calendar, make_schedule(make_disc(FUTURE.replace(hour=11))))

    assert sorted(calendar.kinds()) == ["delete", "insert"]
    assert len(calendar.events_by_id) == 1


def test_many_lessons_are_sent_in_batches_of_fifty(calendar):
    discs = [
        make_disc(FUTURE + dt.timedelta(minutes=i), uid_disc=f"d{i}")
        for i in range(120)
    ]

    errors = do_sync(calendar, make_schedule(*discs))

    assert errors == []
    assert calendar.batches == [50, 50, 20]
    assert len(calendar.events_by_id) == 120


def test_permanent_failure_is_reported_not_raised(calendar):
    calendar.failures["insert"] = http_error(404)

    errors = do_sync(calendar, make_schedule(make_disc(FUTURE)))

    assert len(errors) == 1
    assert "404" in errors[0]
    assert calendar.events_by_id == {}


def test_temporary_failure_is_retried(calendar):
    calendar.failures["insert"] = [http_error(503)]

    errors = do_sync(calendar, make_schedule(make_disc(FUTURE)))

    assert errors == []
    assert len(calendar.events_by_id) == 1


def test_persistent_temporary_failure_is_reported(calendar):
    calendar.failures["insert"] = http_error(503)

    errors = do_sync(calendar, make_schedule(make_disc(FUTURE)))

    assert len(errors) == 1


def test_read_events_follows_pagination():
    calendar = FakeCalendar(page_size=2)
    for i in range(5):
        calendar.add_event(sync.parse_schedule(
            make_schedule(make_disc(FUTURE + dt.timedelta(hours=i), uid_disc=f"d{i}")),
            True, [5],
        )[0])
    start, end = sync.get_window(NOW)

    assert len(sync.read_events(calendar, "cal", start, end)) == 5


def test_read_events_ignores_events_outside_window(calendar):
    seed(calendar, make_schedule(make_disc(dt.datetime(2027, 3, 1, 10, 0))))
    start, end = sync.get_window(NOW)

    assert sync.read_events(calendar, "cal", start, end) == []


@pytest.mark.parametrize("failure, expected", [
    (http_error(403), sync.CalendarUnavailable),
    (http_error(404), sync.CalendarUnavailable),
    (http_error(500), sync.GoogleHttpError),
    (OSError("down"), sync.NetworkError),
    (RefreshError("bad", {"error": "invalid_grant"}), sync.GoogleAccessRevoked),
    (RefreshError("bad", {"error": "other"}), sync.GoogleHttpError),
])
def test_read_events_maps_google_failures(calendar, failure, expected):
    calendar.failures["list"] = failure
    start, end = sync.get_window(NOW)

    with pytest.raises(expected):
        sync.read_events(calendar, "cal", start, end)


def manual_event(start, **extra):
    event = {"summary": "Dentist", "start": start, "end": start}
    event.update(extra)
    return event


def test_manual_events_are_left_alone(calendar):
    future = {"dateTime": "2026-12-03T15:00:00+03:00"}
    calendar.add_event(manual_event(future))
    calendar.add_event(manual_event({"date": "2026-12-04"}))
    calendar.add_event(manual_event(future, extendedProperties={"shared": {"x": "1"}}))
    calendar.add_event(manual_event(future, extendedProperties={"private": {"note": "1"}}))

    errors = do_sync(calendar, make_schedule(make_disc(FUTURE)))

    assert errors == []
    assert calendar.kinds() == ["insert"]
    assert len(calendar.events_by_id) == 5


def test_manual_events_survive_an_empty_schedule(calendar):
    calendar.add_event(manual_event({"dateTime": "2026-12-03T15:00:00+03:00"}))

    errors = do_sync(calendar, make_schedule())

    assert errors == []
    assert calendar.kinds() == []
    assert len(calendar.events_by_id) == 1


def test_event_from_older_version_without_some_properties_is_patched(calendar):
    schedule = make_schedule(make_disc(FUTURE))
    event = sync.parse_schedule(schedule, True, [5])[0]
    del event["extendedProperties"]["private"]["uid_status"]
    del event["extendedProperties"]["private"]["uid_lecturer"]
    calendar.add_event(event)

    errors = do_sync(calendar, schedule)

    assert errors == []
    assert calendar.kinds() == ["patch"]
    stored = next(iter(calendar.events_by_id.values()))
    assert stored["extendedProperties"]["private"]["uid_status"] == "s1"


def test_is_managed():
    managed = sync.parse_schedule(make_schedule(make_disc(FUTURE)), True, [5])[0]

    assert sync.is_managed(managed) is True
    assert sync.is_managed({"start": {"dateTime": "2026-12-03T10:00:00+03:00"}}) is False
    assert sync.is_managed({"start": {"date": "2026-12-03"}, "extendedProperties": {"private": {"uid_disc": "d"}}}) is False
