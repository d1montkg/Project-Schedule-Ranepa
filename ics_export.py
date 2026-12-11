import datetime as dt

import sdo

PRODID = "-//ranepa-schedule//RU"
CALENDAR_NAME = "Расписание РАНХиГС"


def escape_text(value):
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def fold_line(line):
    if len(line.encode("utf-8")) <= 75:
        return line
    parts = []
    current = b""
    limit = 75
    for char in line:
        encoded = char.encode("utf-8")
        if len(current) + len(encoded) > limit:
            parts.append(current.decode("utf-8"))
            current = b""
            limit = 74
        current += encoded
    parts.append(current.decode("utf-8"))
    return "\r\n ".join(parts)


def format_utc(moment):
    return moment.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_event(lesson, stamp, alarm_minutes=(), sdo_mark=False):
    uid = f'{lesson["uid_disc"]}_{lesson["start"].strftime("%Y%m%dT%H%M%S")}@ranepa-schedule'
    description = "\n".join(p for p in (lesson["lecturer"], lesson["type"]) if p)
    title = lesson["summary"]
    if sdo_mark and sdo.is_sdo(lesson["room"]):
        title = f"{sdo.ICS_MARK} {title}"
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f'DTSTART:{format_utc(lesson["start"])}',
        f'DTEND:{format_utc(lesson["end"])}',
        f"SUMMARY:{escape_text(title)}",
    ]
    if lesson["room"]:
        lines.append(f'LOCATION:{escape_text(lesson["room"])}')
    if description:
        lines.append(f"DESCRIPTION:{escape_text(description)}")
    for minutes in alarm_minutes:
        lines.extend([
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escape_text(title)}",
            f"TRIGGER:-PT{minutes}M",
            "END:VALARM",
        ])
    lines.append("END:VEVENT")
    return lines


def build_ics(lessons, alarm_minutes=(), sdo_mark=False):
    stamp = format_utc(dt.datetime.now(dt.timezone.utc))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_text(CALENDAR_NAME)}",
        "X-WR-TIMEZONE:Europe/Moscow",
        "REFRESH-INTERVAL;VALUE=DURATION:PT2H",
        "X-PUBLISHED-TTL:PT2H",
    ]
    for lesson in sorted(lessons, key=lambda x: x["start"]):
        lines.extend(build_event(lesson, stamp, alarm_minutes, sdo_mark))
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_line(line) for line in lines) + "\r\n"