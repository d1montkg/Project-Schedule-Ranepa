import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sdo

FONT_CANDIDATES = [
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
COLUMNS = 4
TILE_W, TILE_H = 230, 130
GAP = 16
BACKGROUND = (255, 255, 255)


def load_font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise SystemExit("Не нашёл шрифт с кириллицей, добавь путь в FONT_CANDIDATES")


def text_color(rgb):
    brightness = (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) / 1000
    return (0, 0, 0) if brightness > 160 else (255, 255, 255)


def main():
    colors = list(sdo.COLORS.values())
    rows = (len(colors) + COLUMNS - 1) // COLUMNS
    width = COLUMNS * TILE_W + (COLUMNS + 1) * GAP
    height = rows * TILE_H + (rows + 1) * GAP
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    name_font = load_font(30)
    hex_font = load_font(20)

    for index, (label, _, hex_code) in enumerate(colors):
        row, column = divmod(index, COLUMNS)
        x = GAP + column * (TILE_W + GAP)
        y = GAP + row * (TILE_H + GAP)
        rgb = tuple(int(hex_code[i:i + 2], 16) for i in (1, 3, 5))
        draw.rounded_rectangle((x, y, x + TILE_W, y + TILE_H), radius=18, fill=rgb)
        ink = text_color(rgb)
        draw.text((x + TILE_W / 2, y + TILE_H / 2 - 12), label,
                  font=name_font, fill=ink, anchor="mm")
        draw.text((x + TILE_W / 2, y + TILE_H / 2 + 26), hex_code,
                  font=hex_font, fill=ink, anchor="mm")

    target = sdo.PALETTE_PATH
    target.parent.mkdir(exist_ok=True)
    image.save(target)
    print(f"Сохранено: {target}")


if __name__ == "__main__":
    main()
