import pytest

import db
import sync_all


NOT_JSON = ("error", "Сайт отдаёт служебную страницу", "NotJsonResponse: ответ не JSON")


@pytest.fixture
def three_users(user_id):
    db.save_user(2, "second", "password", "token", "cal-2")
    db.save_user(3, "third", "password", "token", "cal-3")
    return [1, 2, 3]


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    def install(handler):
        def fake_run_sync(login, password, token, calendar_id, enabled, minutes, **kwargs):
            recorded.append((login, kwargs))
            return handler(login, kwargs)

        monkeypatch.setattr(sync_all.sync, "run_sync", fake_run_sync)
        return recorded

    return install


def status_of(telegram_id):
    user = db.get_user(telegram_id)
    return user["last_status"], user["last_error"], user["last_error_detail"]


def test_all_users_are_synced(three_users, calls):
    recorded = calls(lambda login, kwargs: ("ok", "Готово", None))

    sync_all.sync_all_users()

    assert [login for login, kwargs in recorded] == ["login", "second", "third"]
    assert {status_of(i)[0] for i in three_users} == {"ok"}


def test_run_stops_after_first_non_json_answer(three_users, calls):
    recorded = calls(lambda login, kwargs: NOT_JSON)

    sync_all.sync_all_users()

    assert len(recorded) == 1
    for telegram_id in three_users:
        assert status_of(telegram_id) == ("error", NOT_JSON[1], NOT_JSON[2])


def test_other_errors_do_not_stop_the_run(three_users, calls):
    def handler(login, kwargs):
        if login == "login":
            return ("user_error", "Неверный пароль", "BadCredentials: 401")
        return ("ok", "Готово", None)

    recorded = calls(handler)

    sync_all.sync_all_users()

    assert len(recorded) == 3
    assert status_of(1)[0] == "user_error"
    assert status_of(2)[0] == "ok"


def test_unexpected_exception_is_isolated_to_one_user(three_users, calls):
    def handler(login, kwargs):
        if login == "second":
            raise RuntimeError("boom")
        return ("ok", "Готово", None)

    calls(handler)

    sync_all.sync_all_users()

    assert status_of(1)[0] == "ok"
    assert status_of(2) == (
        "error",
        "Синхронизация не выполнена. Сбой на стороне бота, я уже знаю о проблеме.",
        "RuntimeError",
    )
    assert status_of(3)[0] == "ok"


def test_purge_flag_is_passed_and_cleared_by_callback(user_id, calls):
    db.save_user(user_id, "other-login", "password", "token", "cal")
    recorded = calls(lambda login, kwargs: ("ok", "Готово", None))

    sync_all.sync_all_users()

    kwargs = recorded[0][1]
    assert kwargs["purge"] is True
    kwargs["on_purged"]()
    assert db.get_user(user_id)["purge_calendar"] == 0


def test_purge_flag_is_off_by_default(user_id, calls):
    recorded = calls(lambda login, kwargs: ("ok", "Готово", None))

    sync_all.sync_all_users()

    assert recorded[0][1]["purge"] is False


def test_empty_schedule_callback_never_confirms_on_first_call(user_id, calls):
    recorded = calls(lambda login, kwargs: ("ok", "Готово", None))

    sync_all.sync_all_users()

    on_lessons = recorded[0][1]["on_lessons"]
    assert on_lessons([]) is False


def test_main_stops_without_internet(monkeypatch):
    monkeypatch.setattr(sync_all, "wait_for_internet", lambda: False)

    with pytest.raises(SystemExit) as info:
        sync_all.main()

    assert info.value.code == 1

