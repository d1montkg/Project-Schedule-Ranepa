import pytest
from telegram.error import (
    BadRequest, Conflict, Forbidden, NetworkError, RetryAfter, TimedOut,
)

import bot
from handlers import common, errors


@pytest.mark.parametrize("error, expected", [
    (NetworkError("httpx.ConnectError: down"), True),
    (TimedOut(), True),
    (BadRequest("can't parse entities"), False),
    (Forbidden("blocked"), False),
    (RetryAfter(1), False),
    (Conflict("other instance"), False),
    (RuntimeError("bug"), False),
])
def test_transient_telegram_errors(error, expected):
    assert errors.is_transient_telegram_error(error) is expected


def test_credentials_button_only_for_bad_credentials():
    assert common.credentials_markup(None) is None
    assert common.credentials_markup("ScheduleError: x") is None
    assert common.credentials_markup("GoogleAccessRevoked: invalid_grant") is None

    markup = common.credentials_markup("BadCredentials: 401 при входе в ЛК")
    button = markup.inline_keyboard[0][0]
    assert button.callback_data == "notify:credentials"


def test_empty_schedule_status_texts_exist():
    assert set(bot.OK_DETAIL_TEXTS) == {"empty", "empty_pending"}
