import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import Update
from telegram.ext import CallbackQueryHandler, CommandHandler

import bot
import db
from handlers import delete_account, errors


def make_update(user_id):
    update = MagicMock()
    update.effective_user.id = user_id
    update.effective_message.reply_text = AsyncMock()
    return update


def replies(update):
    return [call.args[0] for call in update.effective_message.reply_text.call_args_list]


def run(coroutine):
    return asyncio.run(coroutine)


def test_status_requires_registration():
    update = make_update(404)

    run(bot.status_command(update, MagicMock()))

    assert "/start" in replies(update)[0]


def test_status_before_first_sync(user_id):
    update = make_update(user_id)

    run(bot.status_command(update, MagicMock()))

    assert "Синхронизаций пока не было" in replies(update)[0]


@pytest.mark.parametrize("status, detail, expected", [
    ("ok", None, "Расписание обновлено."),
    ("ok", "empty", "Ближайших пар нет."),
    ("ok", "empty_pending", "Сайт вернул пустое расписание."),
    ("partial", "x", "Часть пар обработать не удалось."),
    ("error", "x", "Сайт или сервис сейчас недоступны."),
    ("user_error", "x", "Проверь логин и пароль"),
])
def test_status_texts(user_id, status, detail, expected):
    db.save_sync_result(user_id, status, None, detail)
    update = make_update(user_id)

    run(bot.status_command(update, MagicMock()))

    text = replies(update)[0]
    assert expected in text
    assert "Последняя попытка:" in text


def test_sync_requires_registration():
    update = make_update(404)

    run(bot.sync(update, MagicMock()))

    assert "/start" in replies(update)[0]


def test_sync_reports_result_and_stores_it(monkeypatch, user_id):
    monkeypatch.setattr(bot, "run_sync", lambda *a, **k: ("ok", "Готово, расписание обновлено", None))
    update = make_update(user_id)

    run(bot.sync(update, MagicMock()))

    assert replies(update) == ["Синхронизирую, подожди немного...", "Готово, расписание обновлено"]
    assert db.get_user(user_id)["last_status"] == "ok"


def test_sync_bad_credentials_shows_button_and_marks_notified(monkeypatch, user_id):
    monkeypatch.setattr(
        bot, "run_sync",
        lambda *a, **k: ("user_error", "Неверный пароль", "BadCredentials: 401"),
    )
    update = make_update(user_id)

    run(bot.sync(update, MagicMock()))

    assert update.effective_message.reply_text.call_args.kwargs["reply_markup"] is not None
    user = db.get_user(user_id)
    assert (user["last_status"], user["notified"]) == ("user_error", 1)


def test_sync_survives_unexpected_failure(monkeypatch, user_id):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(bot, "run_sync", broken)
    update = make_update(user_id)

    run(bot.sync(update, MagicMock()))

    assert "Календарь не изменён" in replies(update)[-1]


def test_manual_sync_passes_callback_that_never_confirms_empty(monkeypatch, user_id):
    captured = {}

    def fake_run_sync(*args, **kwargs):
        captured["on_lessons"] = kwargs["on_lessons"]
        return ("ok", "Готово", None)

    monkeypatch.setattr(bot, "run_sync", fake_run_sync)
    run(bot.sync(make_update(user_id), MagicMock()))

    results = [captured["on_lessons"]([]) for _ in range(5)]

    assert results == [False] * 5
    assert db.get_user(user_id)["empty_runs"] == 0


def test_help_lists_main_commands():
    update = make_update(1)

    run(bot.help_command(update, MagicMock()))

    text = replies(update)[0]
    for command in ("/sync", "/status", "/reminders", "/ios", "/account", "/start", "/delete"):
        assert command in text


def test_main_registers_all_handlers_and_jobs(monkeypatch):
    started = []
    monkeypatch.setenv("BOT_TOKEN", "123456:TEST-TOKEN")
    monkeypatch.setattr(
        bot.Application, "run_polling", lambda self, **kwargs: started.append(self)
    )

    bot.main()

    app = started[0]
    handlers = [h for group in app.handlers.values() for h in group]
    commands = {c for h in handlers if isinstance(h, CommandHandler) for c in h.commands}
    assert {"sync", "status", "help", "reminders", "ios", "errors", "delete"} <= commands
    assert errors.error_handler in app.error_handlers
    assert {job.name for job in app.job_queue.jobs()} == {
        "notify_job", "admin_job", "errors_job", "cleanup_errors_job",
    }


def test_manual_sync_passes_purge_flag_and_clears_it_when_done(monkeypatch, user_id):
    db.save_user(user_id, "other-login", "password", "refresh-token", "calendar-id")
    captured = {}

    def fake_run_sync(*args, **kwargs):
        captured.update(kwargs)
        return ("ok", "Готово", None)

    monkeypatch.setattr(bot, "run_sync", fake_run_sync)
    run(bot.sync(make_update(user_id), MagicMock()))

    assert captured["purge"] is True
    captured["on_purged"]()
    assert db.get_user(user_id)["purge_calendar"] == 0


def test_manual_sync_without_account_change_does_not_purge(monkeypatch, user_id):
    captured = {}
    monkeypatch.setattr(
        bot, "run_sync", lambda *a, **k: captured.update(k) or ("ok", "Готово", None)
    )

    run(bot.sync(make_update(user_id), MagicMock()))

    assert captured["purge"] is False


def test_menu_lists_delete_command():
    assert "delete" in {command.command for command in bot.COMMANDS}


def test_account_menu_has_erase_button_before_keep_button():
    data = [b.callback_data for row in bot.account_keyboard().inline_keyboard for b in row]

    assert "delete:ask" in data
    assert data.index("delete:ask") < data.index("reg:keep")


def test_account_conversation_routes_erase_button_to_confirmation():
    patterns = [
        h.pattern.pattern for h in bot.conv.states[bot.CHOICE]
        if hasattr(h, "pattern") and h.pattern is not None
    ]

    assert "^delete:ask$" in patterns


def callback_update(data, user_id=5):
    return Update.de_json({
        "update_id": 1,
        "callback_query": {
            "id": "1", "chat_instance": "c", "data": data,
            "from": {"id": user_id, "is_bot": False, "first_name": "t"},
            "message": {
                "message_id": 1, "date": 0, "chat": {"id": user_id, "type": "private"},
                "from": {"id": 9, "is_bot": True, "first_name": "b"}, "text": "x",
            },
        },
    }, None)


def test_erase_button_is_routed_to_confirmation_inside_account_conversation():
    update = callback_update("delete:ask")
    bot.conv._conversations[bot.conv._get_key(update)] = bot.CHOICE

    result = bot.conv.check_update(update)

    assert result is not None
    handler = next(item for item in result if isinstance(item, CallbackQueryHandler))
    assert handler.callback is delete_account.delete_ask


def test_confirm_and_cancel_are_handled_outside_the_conversation(monkeypatch):
    started = []
    monkeypatch.setenv("BOT_TOKEN", "123456:TEST-TOKEN")
    monkeypatch.setattr(
        bot.Application, "run_polling", lambda self, **kwargs: started.append(self)
    )

    bot.main()

    handlers = [h for group in started[0].handlers.values() for h in group]
    delete_handlers = [
        h for h in handlers
        if isinstance(h, CallbackQueryHandler) and h.callback is delete_account.delete_button
    ]
    assert len(delete_handlers) == 1
    pattern = delete_handlers[0].pattern
    assert pattern.match("delete:confirm") and pattern.match("delete:cancel")
    assert not pattern.match("delete:ask")
