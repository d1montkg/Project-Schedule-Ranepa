import datetime as dt

import ics_export
from tests.fakes import MOSCOW


def lesson(**overrides):
    start = dt.datetime(2026, 12, 3, 10, 0, tzinfo=MOSCOW)
    data = {
        "uid_disc": "d1",
        "summary": "Math",
        "room": "101",
        "lecturer": "Ivanov",
        "type": "Lecture",
        "start": start,
        "end": start + dt.timedelta(minutes=90),
    }
    data.update(overrides)
    return data


def test_empty_calendar_is_valid_and_has_no_events():
    text = ics_export.build_ics([])

    assert text.startswith("BEGIN:VCALENDAR\r\n")
    assert text.endswith("END:VCALENDAR\r\n")
    assert "VEVENT" not in text
    assert "REFRESH-INTERVAL;VALUE=DURATION:PT2H" in text


def test_event_has_utc_times_uid_and_fields():
    text = ics_export.build_ics([lesson()])

    assert "DTSTART:20261203T070000Z" in text
    assert "DTEND:20261203T083000Z" in text
    assert "UID:d1_20261203T100000@ranepa-schedule" in text
    assert "SUMMARY:Math" in text
    assert "LOCATION:101" in text
    assert "DESCRIPTION:Ivanov\\nLecture" in text


def test_event_without_room_has_no_location():
    text = ics_export.build_ics([lesson(room="")])

    assert "LOCATION" not in text


def test_event_without_lecturer_and_type_has_no_description():
    text = ics_export.build_ics([lesson(lecturer="", type="")])

    assert "DESCRIPTION" not in text


def test_alarms_are_added_for_each_reminder():
    text = ics_export.build_ics([lesson()], alarm_minutes=(5, 15))

    assert text.count("BEGIN:VALARM") == 2
    assert "TRIGGER:-PT5M" in text
    assert "TRIGGER:-PT15M" in text


def test_events_are_sorted_by_start_time():
    later = lesson(uid_disc="late", start=dt.datetime(2026, 12, 4, 9, 0, tzinfo=MOSCOW))
    earlier = lesson(uid_disc="early")

    text = ics_export.build_ics([later, earlier])

    assert text.index("UID:early") < text.index("UID:late")


def test_text_escaping():
    assert ics_export.escape_text("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"


def test_long_lines_are_folded_to_75_bytes_and_unfold_back():
    summary = "Очень длинное название дисциплины " * 5
    text = ics_export.build_ics([lesson(summary=summary)])

    physical = text.split("\r\n")
    assert all(len(line.encode("utf-8")) <= 75 for line in physical)
    unfolded = text.replace("\r\n ", "")
    assert f"SUMMARY:{ics_export.escape_text(summary)}" in unfolded


def test_short_line_is_not_folded():
    assert ics_export.fold_line("SUMMARY:Math") == "SUMMARY:Math"
