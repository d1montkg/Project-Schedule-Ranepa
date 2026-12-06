import pytest

import reminders as reminders


def test_parse_minutes_sorts_and_removes_duplicates():
    assert reminders.parse_minutes("30, 10 10;60") == [10, 30, 60]


@pytest.mark.parametrize("text", ["", "   ", "abc", "10 min", "0", "-5", "40321", "٣"])
def test_parse_minutes_rejects_bad_input(text):
    with pytest.raises(reminders.ReminderError):
        reminders.parse_minutes(text)


def test_parse_minutes_accepts_boundaries():
    assert reminders.parse_minutes("1 40320") == [1, 40320]


def test_parse_minutes_limits_count():
    assert len(reminders.parse_minutes("1 2 3 4 5")) == 5
    with pytest.raises(reminders.ReminderError):
        reminders.parse_minutes("1 2 3 4 5 6")


def test_human_and_describe():
    assert reminders.human(45) == "45 мин"
    assert reminders.human(120) == "2 ч"
    assert reminders.human(1440) == "1 дн"
    assert reminders.describe([60]) == "1 ч"
    assert reminders.describe([5, 15, 30]) == "5 мин, 15 мин и 30 мин"


def test_settings_key():
    assert reminders.settings_key(True, [5, 15]) == "5,15"
    assert reminders.settings_key(False, [5, 15]) == "off"
    assert reminders.settings_key(True, []) == "off"


def test_build_body():
    assert reminders.build_body(True, [5]) == {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 5}],
    }
    assert reminders.build_body(False, [5]) == {"useDefault": False, "overrides": []}


def test_user_settings_reads_stored_values():
    user = {"reminders_enabled": 1, "reminder_minutes": "10,60"}

    assert reminders.user_settings(user) == (True, [10, 60])


@pytest.mark.parametrize("raw", ["", None, "x,y"])
def test_user_settings_falls_back_to_defaults(raw):
    user = {"reminders_enabled": 0, "reminder_minutes": raw}

    enabled, minutes = reminders.user_settings(user)

    assert enabled is False
    assert minutes == reminders.DEFAULT_MINUTES
    assert minutes is not reminders.DEFAULT_MINUTES
