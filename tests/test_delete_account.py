import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import ReplyKeyboardRemove
from telegram.ext import ConversationHandler

import db
from handlers import delete_account


@pytest.fixture
def revoked(monkeypatch):
    calls = []
    monkeypatch.setattr(
        delete_account.google_auth, "revoke_token", lambda token: calls.append(token) or True
    )
    return calls


def make_update(user_id):
    update = MagicMock()
    update.effective_user.id = user_id
    update.effective_message.reply_text = AsyncMock()
    return update


def make_button(data, user_id):
    update = MagicMock()
    query = MagicMock()
    query.data = data
    query.from_user.id = user_id
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.message.reply_text = AsyncMock()
    update.callback_query = query
    return update, query


def press(data, user_id):
    update, query = make_button(data, user_id)
    context = MagicMock()
    context.user_data = {"junk": 1}
    handler = delete_account.delete_ask if data == "delete:ask" else delete_account.delete_button
    result = asyncio.run(handler(update, context))
    return query, context, result


def shown_text(query):
    return query.edit_message_text.call_args.args[0]


def callback_data(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def test_delete_command_requires_registration():
    update = make_update(404)

    asyncio.run(delete_account.delete_command(update, MagicMock()))

    assert "/start" in update.effective_message.reply_text.call_args.args[0]


def test_delete_command_asks_for_confirmation_and_deletes_nothing(user_id, revoked):
    update = make_update(user_id)

    asyncio.run(delete_account.delete_command(update, MagicMock()))

    kwargs = update.effective_message.reply_text.call_args.kwargs
    assert callback_data(kwargs["reply_markup"]) == ["delete:confirm", "delete:cancel"]
    assert "нельзя отменить" in update.effective_message.reply_text.call_args.args[0]
    assert db.get_user(user_id) is not None
    assert revoked == []


def test_account_menu_button_shows_confirmation_and_ends_conversation(user_id, revoked):
    query, context, result = press("delete:ask", user_id)

    assert result == ConversationHandler.END
    assert callback_data(query.edit_message_text.call_args.kwargs["reply_markup"]) == [
        "delete:confirm", "delete:cancel",
    ]
    assert db.get_user(user_id) is not None
    assert revoked == []


def test_account_menu_button_for_unknown_user(revoked):
    query, context, result = press("delete:ask", 404)

    assert result == ConversationHandler.END
    assert "нет в базе" in shown_text(query)


def test_cancel_keeps_everything(user_id, revoked):
    query, context, result = press("delete:cancel", user_id)

    assert "Отменено" in shown_text(query)
    assert db.get_user(user_id) is not None
    assert revoked == []


def test_confirm_removes_user_and_everything_attached(user_id, revoked):
    db.save_lessons(user_id, [])
    token = db.get_or_create_ics_token(user_id)
    db.log_error("handler", "E", "m", "tb", user_id)

    query, context, result = press("delete:confirm", user_id)

    assert db.get_user(user_id) is None
    assert db.get_user_lessons(user_id) == []
    assert db.get_user_by_ics_token(token) is None
    assert db.get_error(1)["telegram_id"] is None
    assert revoked == ["refresh-token"]
    assert context.user_data == {}
    text = shown_text(query)
    assert "стёрт из бота" in text
    assert "отозван" in text
    assert "остались" in text
    markup = query.message.reply_text.call_args.kwargs["reply_markup"]
    assert isinstance(markup, ReplyKeyboardRemove)


def test_confirm_when_google_refuses_to_revoke(monkeypatch, user_id):
    monkeypatch.setattr(delete_account.google_auth, "revoke_token", lambda token: False)

    query, context, result = press("delete:confirm", user_id)

    assert db.get_user(user_id) is None
    assert "myaccount.google.com/permissions" in shown_text(query)


def test_confirm_for_unknown_user_does_nothing(revoked):
    query, context, result = press("delete:confirm", 404)

    assert "нет в базе" in shown_text(query)
    assert revoked == []


def test_confirm_keeps_other_users(user_id, revoked):
    db.save_user(2, "other", "password", "token", "cal-2")

    press("delete:confirm", user_id)

    assert db.get_user(2) is not None
