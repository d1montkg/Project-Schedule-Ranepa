import functools

import pytest

import db
import sync
from tests.fakes import (
    FakeCalendar, install_site, make_disc, make_schedule, tomorrow_at,
)
from tests.test_sync_schedule import http_error


@pytest.fixture(autouse=True)
def connected_google(monkeypatch, calendar):
    monkeypatch.setattr(sync.google_auth, "build_calendar_service", lambda token: calendar)
    monkeypatch.setattr(sync.time, "sleep", lambda seconds: None)


@pytest.fixture
def do_sync(monkeypatch, user_id):
    def run(schedule=None, mode="json", callback="cron"):
        install_site(monkeypatch, schedule, mode)
        if callback == "cron":
            on_lessons = functools.partial(db.store_lessons, user_id)
        elif callback == "manual":
            on_lessons = functools.partial(db.store_lessons, user_id, count_empty=False)
        else:
            on_lessons = None
        return sync.run_sync(
            "login", "password", "token", "cal", True, [5], on_lessons=on_lessons
        )
    return run


@pytest.fixture
def state(user_id, calendar):
    def read():
        return (
            len(calendar.events_by_id),
            len(db.get_user_lessons(user_id)),
            db.get_user(user_id)["empty_runs"],
        )
    return read


@pytest.fixture
def one():
    return make_schedule(make_disc(tomorrow_at(10)))


@pytest.fixture
def two():
    return make_schedule(
        make_disc(tomorrow_at(10)),
        make_disc(tomorrow_at(12), uid_disc="d2", name="Physics"),
    )


EMPTY = make_schedule()


def test_first_sync_creates_events_and_lessons(do_sync, state, one):
    status, message, detail = do_sync(one)

    assert (status, detail) == ("ok", None)
    assert state() == (1, 1, 0)


@pytest.mark.parametrize("mode", ["captcha_login", "captcha_schedule"])
def test_captcha_is_an_error_and_changes_nothing(do_sync, state, one, mode):
    do_sync(one)

    status, message, detail = do_sync(EMPTY, mode=mode)

    assert status == "error"
    assert detail.startswith("ScheduleError")
    assert state() == (1, 1, 0)


def test_wrong_password_is_a_user_error(do_sync, state, one):
    status, message, detail = do_sync(one, mode="bad_credentials")

    assert status == "user_error"
    assert detail.startswith("BadCredentials")


def test_missing_google_token_is_a_user_error():
    status, message, detail = sync.run_sync("login", "password", "", "cal", True, [5])

    assert status == "user_error"


def test_empty_schedule_is_applied_only_on_third_run(do_sync, state, one):
    do_sync(one)

    first = do_sync(EMPTY)
    assert (first[0], first[2]) == ("ok", "empty_pending")
    assert state() == (1, 1, 1)

    second = do_sync(EMPTY)
    assert (second[0], second[2]) == ("ok", "empty_pending")
    assert state() == (1, 1, 2)

    third = do_sync(EMPTY)
    assert (third[0], third[2]) == ("ok", "empty")
    assert state() == (0, 0, 3)


def test_lessons_return_after_confirmed_empty_period(do_sync, state, one):
    do_sync(one)
    for _ in range(3):
        do_sync(EMPTY)

    status, message, detail = do_sync(one)

    assert (status, detail) == ("ok", None)
    assert state() == (1, 1, 0)


def test_non_empty_answer_resets_the_empty_counter(do_sync, state, one):
    do_sync(one)
    do_sync(EMPTY)
    do_sync(EMPTY)

    do_sync(one)

    assert state() == (1, 1, 0)
    do_sync(EMPTY)
    assert state() == (1, 1, 1)


def test_manual_sync_never_confirms_empty_schedule(do_sync, state, one):
    do_sync(one)

    for _ in range(3):
        status, message, detail = do_sync(EMPTY, callback="manual")
        assert (status, detail) == ("ok", "empty_pending")

    assert state() == (1, 1, 0)


def test_sync_without_callback_never_applies_empty_schedule(do_sync, state, one):
    do_sync(one)

    status, message, detail = do_sync(EMPTY, callback=None)

    assert (status, detail) == ("ok", "empty_pending")
    assert state() == (1, 1, 0)


def test_manual_sync_updates_lessons_table(do_sync, state, one, two):
    do_sync(one)

    do_sync(two, callback="manual")

    assert state() == (2, 2, 0)


def test_manual_sync_keeps_confirmed_empty_state(do_sync, state, one):
    do_sync(one)
    for _ in range(3):
        do_sync(EMPTY)

    status, message, detail = do_sync(EMPTY, callback="manual")

    assert (status, detail) == ("ok", "empty")
    assert state() == (0, 0, 3)


def test_partially_empty_window_deletes_missing_lessons_immediately(
    do_sync, state, one, two
):
    do_sync(two)

    do_sync(one)

    assert state() == (1, 1, 0)


def test_google_access_revoked_is_a_user_error(do_sync, calendar, one):
    from google.auth.exceptions import RefreshError
    calendar.failures["list"] = RefreshError("bad", {"error": "invalid_grant"})

    status, message, detail = do_sync(one)

    assert status == "user_error"
    assert detail.startswith("GoogleAccessRevoked")


def test_missing_calendar_is_a_user_error(do_sync, calendar, one):
    calendar.failures["list"] = http_error(404)

    status, message, detail = do_sync(one)

    assert status == "user_error"
    assert detail.startswith("CalendarUnavailable")


def test_network_failure_to_google_is_an_error(do_sync, calendar, one):
    calendar.failures["list"] = OSError("down")

    status, message, detail = do_sync(one)

    assert status == "error"
    assert detail.startswith("NetworkError")


def test_failed_events_give_partial_status(do_sync, calendar, one):
    calendar.failures["insert"] = http_error(404)

    status, message, detail = do_sync(one)

    assert status == "partial"
