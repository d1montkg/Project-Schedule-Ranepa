import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import db
from handlers import errors, ios, jobs, reminders_dialog
from handlers.common import ADMIN_ID


def make_update(user_id=ADMIN_ID):
    update = MagicMock()
    update.effective_user.id = user_id
    update.effective_message.reply_text = AsyncMock()
    return update


def make_context(args=None, job=None):
    context = MagicMock()
    context.args = args or []
    context.job = job
    context.bot.send_message = AsyncMock()
    return context


def make_query(data, user_id=1):
    query = MagicMock()
    query.data = data
    query.from_user.id = user_id
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.message.reply_text = AsyncMock()
    return query


def sent_text(update):
    return update.effective_message.reply_text.call_args.args[0]


def run(coroutine):
    return asyncio.run(coroutine)


def test_errors_command_ignores_everyone_but_admin():
    update = make_update(ADMIN_ID + 1)

    run(errors.errors_command(update, make_context()))

    update.effective_message.reply_text.assert_not_called()


def test_errors_command_without_errors():
    update = make_update()

    run(errors.errors_command(update, make_context()))

    assert sent_text(update) == "Ошибок нет."


def test_errors_command_lists_numbered_errors_with_hint():
    db.log_error("handler", "ValueError", "first", "tb", None)
    db.log_error("job x", "KeyError", "second", "tb", None)
    update = make_update()

    run(errors.errors_command(update, make_context()))

    text = sent_text(update)
    assert text.index("#2") < text.index("#1")
    assert "KeyError: second" in text
    assert text.endswith("/errors <номер>")


def test_errors_command_shows_full_record_by_number():
    db.log_error("handler", "ValueError", "boom", "Traceback line", 42)
    update = make_update()

    run(errors.errors_command(update, make_context(["#1"])))

    text = sent_text(update)
    assert text.startswith("#1 ")
    assert "ValueError: boom" in text
    assert "Пользователь: 42" in text
    assert text.endswith("Traceback line")


def test_errors_command_cuts_long_traceback_from_the_start():
    db.log_error("handler", "ValueError", "boom", "x" * 3990 + "THE-END", None)
    update = make_update()

    run(errors.errors_command(update, make_context(["1"])))

    text = sent_text(update)
    assert len(text) <= 4000
    assert "…" in text
    assert text.endswith("THE-END")


@pytest.mark.parametrize("arg, expected", [
    ("abc", "Нужен номер ошибки"),
    ("999", "Ошибки с таким номером нет."),
])
def test_errors_command_rejects_bad_numbers(arg, expected):
    update = make_update()

    run(errors.errors_command(update, make_context([arg])))

    assert expected in sent_text(update)


def test_error_handler_skips_transient_network_errors():
    from telegram.error import NetworkError
    context = make_context()
    context.error = NetworkError("httpx.ConnectError: down")

    run(errors.error_handler(None, context))

    assert db.get_recent_errors(10) == []


def test_error_handler_records_other_errors():
    context = make_context()
    context.error = RuntimeError("boom")

    run(errors.error_handler(None, context))

    row = db.get_recent_errors(10)[0]
    assert (row["source"], row["error_type"], row["message"]) == ("other", "RuntimeError", "boom")


def test_error_handler_records_job_name_as_source():
    context = make_context(job=SimpleNamespace(name="notify_job"))
    context.error = RuntimeError("boom")

    run(errors.error_handler(None, context))

    assert db.get_recent_errors(10)[0]["source"] == "job notify_job"


def test_errors_job_sends_one_grouped_summary_and_marks_reported():
    for name in ("A", "A", "B"):
        db.log_error("handler", name, "m", "tb", None)
    context = make_context()

    run(jobs.errors_job(context))

    kwargs = context.bot.send_message.call_args.kwargs
    assert kwargs["chat_id"] == ADMIN_ID
    assert "Новых ошибок: 3" in kwargs["text"]
    assert "handler: A ×2" in kwargs["text"]
    assert db.get_unreported_errors() == []


def test_errors_job_keeps_errors_when_sending_fails():
    db.log_error("handler", "A", "m", "tb", None)
    context = make_context()
    context.bot.send_message.side_effect = RuntimeError("telegram down")

    run(jobs.errors_job(context))

    assert len(db.get_unreported_errors()) == 1


def test_errors_job_is_silent_without_errors():
    context = make_context()

    run(jobs.errors_job(context))

    context.bot.send_message.assert_not_called()


def test_notify_job_adds_button_only_for_bad_credentials(user_id):
    db.save_sync_result(user_id, "user_error", "Неверный пароль", "BadCredentials: 401")
    context = make_context()

    run(jobs.notify_job(context))

    kwargs = context.bot.send_message.call_args.kwargs
    assert kwargs["chat_id"] == user_id
    assert kwargs["reply_markup"] is not None
    assert db.get_users_to_notify() == []


def test_notify_job_has_no_button_for_google_problem(user_id):
    db.save_sync_result(user_id, "user_error", "Доступ отозван", "GoogleAccessRevoked: x")
    context = make_context()

    run(jobs.notify_job(context))

    assert context.bot.send_message.call_args.kwargs["reply_markup"] is None


def test_notify_job_retries_later_when_sending_fails(user_id):
    db.save_sync_result(user_id, "user_error", "Неверный пароль", "BadCredentials: 401")
    context = make_context()
    context.bot.send_message.side_effect = RuntimeError("telegram down")

    run(jobs.notify_job(context))

    assert len(db.get_users_to_notify()) == 1


def test_admin_job_reports_problem_users_once(user_id):
    db.save_sync_result(user_id, "error", "Сайт недоступен", "ScheduleError: captcha")
    context = make_context()

    run(jobs.admin_job(context))

    kwargs = context.bot.send_message.call_args.kwargs
    assert kwargs["chat_id"] == ADMIN_ID
    assert "Проблемы синхронизации: 1" in kwargs["text"]
    assert f"<code>{user_id}</code>" in kwargs["text"]
    assert db.get_users_for_admin() == []


def test_ios_command_without_configured_address(monkeypatch):
    monkeypatch.setattr(ios, "ICS_BASE_URL", "")
    update = make_update(1)

    run(ios.ios_command(update, make_context()))

    assert "не настроена" in sent_text(update)


def test_ios_command_requires_registration(monkeypatch):
    monkeypatch.setattr(ios, "ICS_BASE_URL", "https://schedule.example.com")
    update = make_update(404)

    run(ios.ios_command(update, make_context()))

    assert "/start" in sent_text(update)


def test_ios_command_sends_personal_link(monkeypatch, user_id):
    monkeypatch.setattr(ios, "ICS_BASE_URL", "https://schedule.example.com")
    update = make_update(user_id)

    run(ios.ios_command(update, make_context()))

    token = db.get_or_create_ics_token(user_id)
    assert f"https://schedule.example.com/cal/{token}.ics" in sent_text(update)
    assert update.effective_message.reply_text.call_args.kwargs["parse_mode"] == "HTML"


def test_ios_button_reset_replaces_token(monkeypatch, user_id):
    monkeypatch.setattr(ios, "ICS_BASE_URL", "https://schedule.example.com")
    old = db.get_or_create_ics_token(user_id)
    update = make_update(user_id)
    update.callback_query = make_query("ios:reset", user_id)

    run(ios.ios_button(update, make_context()))

    new = db.get_or_create_ics_token(user_id)
    assert new != old
    assert db.get_user_by_ics_token(old) is None


def test_ios_button_cancel_keeps_token(user_id):
    old = db.get_or_create_ics_token(user_id)
    update = make_update(user_id)
    update.callback_query = make_query("ios:cancel", user_id)

    run(ios.ios_button(update, make_context()))

    assert db.get_or_create_ics_token(user_id) == old


def test_reminders_command_requires_registration():
    update = make_update(404)

    run(reminders_dialog.reminders_command(update, make_context()))

    assert "/start" in sent_text(update)


def test_reminders_command_shows_current_settings(user_id):
    update = make_update(user_id)

    run(reminders_dialog.reminders_command(update, make_context()))

    assert "Напоминания включены: за 5 мин, 15 мин и 30 мин" in sent_text(update)


def test_reminders_button_toggle_and_preset(user_id):
    update = make_update(user_id)
    update.callback_query = make_query("rem:toggle", user_id)

    run(reminders_dialog.reminders_button(update, make_context()))

    assert db.get_user(user_id)["reminders_enabled"] == 0

    update.callback_query = make_query("rem:preset:p2", user_id)
    run(reminders_dialog.reminders_button(update, make_context()))

    user = db.get_user(user_id)
    assert (user["reminders_enabled"], user["reminder_minutes"]) == (1, "10")


def test_reminders_input_saves_valid_minutes(user_id):
    update = make_update(user_id)
    update.message.text = "60, 10"
    update.message.reply_text = AsyncMock()

    state = run(reminders_dialog.reminders_input(update, make_context()))

    assert state == reminders_dialog.ConversationHandler.END
    assert db.get_user(user_id)["reminder_minutes"] == "10,60"


def test_reminders_input_asks_again_on_bad_text(user_id):
    update = make_update(user_id)
    update.message.text = "abc"
    update.message.reply_text = AsyncMock()

    state = run(reminders_dialog.reminders_input(update, make_context()))

    assert state == reminders_dialog.REMINDER_INPUT
    assert db.get_user(user_id)["reminder_minutes"] == "5,15,30"


def add_problem_user(telegram_id, login, status, detail):
    db.save_user(telegram_id, login, "password", "token", "cal")
    db.save_sync_result(telegram_id, status, "message", detail)


def test_admin_job_groups_identical_errors_into_one_block():
    for telegram_id, login in ((1, "a"), (2, "b"), (3, "c")):
        add_problem_user(telegram_id, login, "error", "NotJsonResponse: text/html")
    context = make_context()

    run(jobs.admin_job(context))

    text = context.bot.send_message.call_args.kwargs["text"]
    assert "Проблемы синхронизации: 3" in text
    assert text.count("NotJsonResponse") == 1
    assert "error ×3" in text
    for telegram_id in (1, 2, 3):
        assert f"<code>{telegram_id}</code>" in text
    assert db.get_users_for_admin() == []


def test_admin_job_keeps_different_errors_apart():
    add_problem_user(1, "a", "error", "NotJsonResponse: text/html")
    add_problem_user(2, "b", "user_error", "BadCredentials: 401")
    context = make_context()

    run(jobs.admin_job(context))

    text = context.bot.send_message.call_args.kwargs["text"]
    assert "NotJsonResponse" in text and "BadCredentials" in text
    assert "×" not in text
    assert "ЛК: a" in text and "ЛК: b" in text


def test_admin_job_escapes_html_in_errors():
    add_problem_user(1, "<b>x</b>", "error", "Err: <script>")
    context = make_context()

    run(jobs.admin_job(context))

    text = context.bot.send_message.call_args.kwargs["text"]
    assert "<script>" not in text
    assert "&lt;script&gt;" in text