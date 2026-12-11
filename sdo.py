import re
from pathlib import Path

COLORS = {
    "lavender": ("Лаванда", "1", "#7986CB"),
    "sage": ("Шалфей", "2", "#33B679"),
    "grape": ("Виноград", "3", "#8E24AA"),
    "flamingo": ("Фламинго", "4", "#E67C73"),
    "banana": ("Банан", "5", "#F6BF26"),
    "tangerine": ("Мандарин", "6", "#F4511E"),
    "peacock": ("Павлин", "7", "#039BE5"),
    "graphite": ("Графит", "8", "#616161"),
    "blueberry": ("Черника", "9", "#3F51B5"),
    "basil": ("Базилик", "10", "#0B8043"),
    "tomato": ("Томат", "11", "#D50000"),
}

ICS_MARK = "💻"
COLOR_IDS = {color_id for _, color_id, _ in COLORS.values()}
PALETTE_PATH = Path(__file__).parent / "assets" / "sdo_palette.png"
SDO_PATTERN = re.compile(r"сдо\b")


def is_sdo(room):
    return SDO_PATTERN.match((room or "").strip().casefold()) is not None


def user_color(user):
    try:
        value = user["sdo_color"]
    except (KeyError, IndexError):
        return ""
    return value if value in COLOR_IDS else ""


def color_label(color_id):
    for label, value, _ in COLORS.values():
        if value == color_id:
            return label
    return ""
