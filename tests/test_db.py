import datetime as dt
import sqlite3

import pytest

import db
from fakes import MOSCOW


def lesson(uid="d1", hour=10):
    start = dt.datetime(2026, 12, 3, hour, 0, tzinfo=MOSCOW)
    return {
        "uid_disc": uid,
        "start": start,
        "end": start + dt.timedelta(minutes=90),
        "summary": "Math",
        "room": "101",
        "lecturer": "Ivanov",
        "type": "Lecture",
    }


def add_error(created_at, reported):
    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO errors
            (created_at, source, error_type, message, traceback, telegram_id, reported)
            VALUES (?, 'handler', 'E', 'm', 'tb', NULL, ?)
            """,
            (created_at, reported),
        )


def days_ago(days):
    moment = dt.datetime.now(tz=db.MOSCOW_TZ) - dt.timedelta(days=days)
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def test_save_lessons_replaces_the_whole_set(user_id):
    db.save_lessons(user_id, [lesson("a"), lesson("b", 12)])
    db.save_lessons(user_id, [lesson("c")])

    assert [x["uid_disc"] for x in db.get_user_lessons(user_id)] == ["c"]


def test_lessons_round_trip_keeps_times(user_id):
    db.save_lessons(user_id, [lesson()])

    stored = db.get_user_lessons(user_id)[0]

    assert stored["start"] == lesson()["start"]
    assert stored["end"] == lesson()["end"]
    assert stored["room"] == "101"
    assert stored["type"] == "Lecture"


def test_lessons_are_separated_by_user(user_id):
    db.save_user(2, "other", "password", "token", "cal")
    db.save_lessons(1, [lesson("a")])
    db.save_lessons(2, [lesson("b")])

    assert [x["uid_disc"] for x in db.get_user_lessons(1)] == ["a"]
    assert [x["uid_disc"] for x in db.get_user_lessons(2)] == ["b"]


def test_store_lessons_saves_and_resets_counter(user_id):
    db.store_lessons(user_id, [])

    assert db.store_lessons(user_id, [lesson()]) is True

    assert db.get_user(user_id)["empty_runs"] == 0
    assert len(db.get_user_lessons(user_id)) == 1


def test_store_lessons_confirms_empty_on_third_call(user_id):
    db.save_lessons(user_id, [lesson()])

    results = [db.store_lessons(user_id, []) for _ in range(3)]

    assert results == [False, False, True]
    assert db.get_user_lessons(user_id) == []


def test_store_lessons_without_counting_never_confirms(user_id):
    db.save_lessons(user_id, [lesson()])

    results = [db.store_lessons(user_id, [], count_empty=False) for _ in range(5)]

    assert results == [False] * 5
    assert db.get_user(user_id)["empty_runs"] == 0
    assert len(db.get_user_lessons(user_id)) == 1


def test_store_lessons_for_unknown_user_does_not_confirm():
    assert db.store_lessons(999, []) is False


def test_init_db_adds_missing_columns_to_old_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE users (telegram_id INTEGER PRIMARY KEY, login TEXT)")
        conn.execute("INSERT INTO users (telegram_id, login) VALUES (7, 'x')")
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", path)

    db.init_db()
    db.init_db()

    with db.get_connection() as conn:
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(users)")]
        empty_runs = conn.execute(
            "SELECT empty_runs FROM users WHERE telegram_id = 7"
        ).fetchone()["empty_runs"]
    assert "ics_token" in columns
    assert "empty_runs" in columns
    assert empty_runs == 0


def test_secrets_are_encrypted_at_rest(user_id):
    with db.get_connection() as conn:
        raw = conn.execute("SELECT * FROM users").fetchone()

    assert raw["password"] != "password"
    assert raw["google_token"] != "refresh-token"
    assert db.get_password(user_id) == "password"
    assert db.decrypt_google_token(db.get_user(user_id)) == "refresh-token"


def test_unknown_user_password_raises():
    with pytest.raises(db.UserNotFound):
        db.get_password(404)


def test_ok_result_clears_notification_flags(user_id):
    db.save_sync_result(user_id, "user_error", "bad", "BadCredentials: x")
    db.mark_notified(user_id)
    db.mark_admin_notified([user_id])

    db.save_sync_result(user_id, "ok", None, None)

    user = db.get_user(user_id)
    assert (user["notified"], user["admin_notified"]) == (0, 0)


def test_error_result_keeps_notification_flags(user_id):
    db.save_sync_result(user_id, "user_error", "bad", "BadCredentials: x")
    db.mark_notified(user_id)

    db.save_sync_result(user_id, "user_error", "bad", "BadCredentials: x")

    assert db.get_user(user_id)["notified"] == 1


def test_users_to_notify_include_error_detail(user_id):
    db.save_sync_result(user_id, "user_error", "bad", "BadCredentials: 401")

    rows = db.get_users_to_notify()

    assert [(r["telegram_id"], r["last_error_detail"]) for r in rows] == [
        (user_id, "BadCredentials: 401")
    ]
    db.mark_notified(user_id)
    assert db.get_users_to_notify() == []


def test_users_to_notify_ignore_other_statuses(user_id):
    db.save_sync_result(user_id, "error", "site down", "ScheduleError: x")

    assert db.get_users_to_notify() == []


def test_admin_list_contains_problem_users_once(user_id):
    db.save_sync_result(user_id, "error", "site down", "ScheduleError: x")

    assert [r["telegram_id"] for r in db.get_users_for_admin()] == [user_id]
    db.mark_admin_notified([user_id])
    assert db.get_users_for_admin() == []


def test_ics_token_is_stable_until_reset(user_id):
    token = db.get_or_create_ics_token(user_id)

    assert db.get_or_create_ics_token(user_id) == token
    assert db.get_user_by_ics_token(token)["telegram_id"] == user_id

    new_token = db.reset_ics_token(user_id)

    assert new_token != token
    assert db.get_user_by_ics_token(token) is None
    assert db.get_user_by_ics_token(new_token)["telegram_id"] == user_id


def test_ics_token_for_unknown_user_raises():
    with pytest.raises(db.UserNotFound):
        db.get_or_create_ics_token(404)


def test_log_error_truncates_long_fields():
    db.log_error("handler", "ValueError", "m" * 800, "t" * 6000, 5)

    row = db.get_error(1)

    assert len(row["message"]) == 500
    assert len(row["traceback"]) == 4000
    assert row["telegram_id"] == 5


def test_recent_errors_are_newest_first_and_have_ids():
    db.log_error("handler", "A", "first", "tb", None)
    db.log_error("job", "B", "second", "tb", None)

    rows = db.get_recent_errors(10)

    assert [(r["id"], r["error_type"]) for r in rows] == [(2, "B"), (1, "A")]


def test_get_error_unknown_id_returns_none():
    assert db.get_error(123) is None


def test_reported_errors_are_marked_up_to_given_id():
    for name in "abc":
        db.log_error("handler", name, "m", "tb", None)

    db.mark_errors_reported(2)

    assert [r["id"] for r in db.get_unreported_errors()] == [3]


def test_cleanup_removes_only_old_reported_errors():
    add_error(days_ago(40), 1)
    add_error(days_ago(40), 0)
    add_error(days_ago(29), 1)
    add_error(days_ago(1), 1)
    add_error(days_ago(31), 1)

    deleted = db.delete_old_errors()

    assert deleted == 2
    assert sorted(r["id"] for r in db.get_recent_errors(10)) == [2, 3, 4]


def test_connection_is_closed_after_use():
    with db.get_connection() as conn:
        conn.execute("SELECT 1")

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_connection_rolls_back_and_closes_on_error():
    with pytest.raises(RuntimeError):
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO errors (created_at, source, error_type, message, traceback)"
                " VALUES ('2026-12-01 10:00:00', 's', 'E', 'm', 'tb')"
            )
            raise RuntimeError("boom")

    assert db.get_recent_errors(10) == []
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_database_uses_wal_journal():
    with db.get_connection() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]

    assert mode == "wal"


def purge_flag(user_id):
    return db.get_user(user_id)["purge_calendar"]


def test_changing_login_schedules_calendar_purge_and_drops_old_lessons(user_id):
    db.save_lessons(user_id, [lesson()])
    db.store_lessons(user_id, [])

    db.save_user(user_id, "other-login", "password", "refresh-token", "calendar-id")

    assert purge_flag(user_id) == 1
    assert db.get_user_lessons(user_id) == []
    assert db.get_user(user_id)["empty_runs"] == 0


@pytest.mark.parametrize("login", ["login", "  LOGIN ", "Login"])
def test_same_login_does_not_schedule_purge(user_id, login):
    db.save_lessons(user_id, [lesson()])

    db.save_user(user_id, login, "new-password", "refresh-token", "calendar-id")

    assert purge_flag(user_id) == 0
    assert len(db.get_user_lessons(user_id)) == 1


def test_first_registration_does_not_schedule_purge():
    db.save_user(5, "someone", "password", "token", "cal")

    assert db.get_user(5)["purge_calendar"] == 0


def test_clear_purge_resets_the_flag(user_id):
    db.save_user(user_id, "other-login", "password", "refresh-token", "calendar-id")

    db.clear_purge(user_id)

    assert purge_flag(user_id) == 0


def test_same_login_helper():
    assert db.same_login("A", " a ") is True
    assert db.same_login("a", "b") is False
    assert db.same_login(None, "") is True


def test_delete_user_removes_user_lessons_and_unlinks_errors(user_id):
    db.save_user(2, "other", "password", "token", "cal-2")
    db.save_lessons(1, [lesson("a")])
    db.save_lessons(2, [lesson("b")])
    token = db.get_or_create_ics_token(1)
    db.log_error("handler", "E", "m", "tb", 1)

    assert db.delete_user(1) is True

    assert db.get_user(1) is None
    assert db.get_user_lessons(1) == []
    assert db.get_user_by_ics_token(token) is None
    assert db.get_error(1)["telegram_id"] is None
    assert db.get_user(2) is not None
    assert [x["uid_disc"] for x in db.get_user_lessons(2)] == ["b"]


def test_delete_unknown_user_returns_false():
    assert db.delete_user(404) is False
