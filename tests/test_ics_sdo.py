import datetime as dt

import ics_export

MSK = dt.timezone(dt.timedelta(hours=3))


def make_lesson(room):
    return {
        "uid_disc": "d1",
        "summary": "Math",
        "room": room,
        "lecturer": "Ivanov",
        "type": "Lecture",
        "start": dt.datetime(2026, 12, 21, 10, 0, tzinfo=MSK),
        "end": dt.datetime(2026, 12, 21, 11, 20, tzinfo=MSK),
    }


def summaries(ics):
    return [line for line in ics.split("\r\n") if line.startswith("SUMMARY:")]


def test_sdo_lesson_gets_mark_when_enabled():
    ics = ics_export.build_ics([make_lesson("СДО - СДО / дистанционно")], sdo_mark=True)

    assert summaries(ics) == ["SUMMARY:💻 Math"]


def test_regular_lesson_has_no_mark_when_enabled():
    ics = ics_export.build_ics([make_lesson("101")], sdo_mark=True)

    assert summaries(ics) == ["SUMMARY:Math"]


def test_sdo_lesson_has_no_mark_when_disabled():
    ics = ics_export.build_ics([make_lesson("СДО - СДО / дистанционно")])

    assert summaries(ics) == ["SUMMARY:Math"]


def test_alarm_description_uses_marked_title():
    ics = ics_export.build_ics(
        [make_lesson("СДО")], alarm_minutes=[10], sdo_mark=True
    )

    assert "DESCRIPTION:💻 Math" in ics
