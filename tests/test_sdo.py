import re

import pytest

import sdo


@pytest.mark.parametrize("room", [
    "СДО - СДО / дистанционно (СДО / дистанционно)",
    "сдо",
    "  СДО / дистанционно",
])
def test_is_sdo_true(room):
    assert sdo.is_sdo(room)


@pytest.mark.parametrize("room", [
    "",
    None,
    "Ауд. 305 (Корпус 1)",
    "Модуль СДО",
    "СДОМ-12",
])
def test_is_sdo_false(room):
    assert not sdo.is_sdo(room)


def test_user_color_valid():
    assert sdo.user_color({"sdo_color": "6"}) == "6"


@pytest.mark.parametrize("user", [{}, {"sdo_color": ""}, {"sdo_color": "99"}])
def test_user_color_missing_or_invalid(user):
    assert sdo.user_color(user) == ""


def test_color_label():
    assert sdo.color_label("6") == "Мандарин"
    assert sdo.color_label("0") == ""


def test_colors_cover_all_google_event_colors():
    ids = [color_id for _, color_id, _ in sdo.COLORS.values()]
    assert sorted(ids, key=int) == [str(n) for n in range(1, 12)]


def test_colors_have_valid_hex():
    for _, _, hex_code in sdo.COLORS.values():
        assert re.fullmatch(r"#[0-9A-F]{6}", hex_code)


def test_palette_image_exists():
    assert sdo.PALETTE_PATH.exists()
