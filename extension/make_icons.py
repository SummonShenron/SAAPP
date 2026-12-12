"""Draws the extension's icon (icons/icon16.png ... icon128.png): Patchy peeking over the edge of a page. Run from this folder after changing it: python make_icons.py (needs Pillow).

Drawn on a 64 by 64 grid, large, then shrunk for smooth edges. The 16 px one leaves out the antenna and the page's text lines, which would be mud at that size."""
from pathlib import Path

from PIL import Image, ImageDraw

SCALE = 16                       # pixels per grid unit while drawing
ORANGE, DARK, VISOR, EYE, PAPER, LINE = "#cf8a5a", "#121316", "#0c1016", "#ffc79e", "#f5f1ea", "#b9b2a7"


def draw(small: bool) -> Image.Image:
    image = Image.new("RGBA", (64 * SCALE, 64 * SCALE), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    box = lambda x0, y0, x1, y1: [x0 * SCALE, y0 * SCALE, x1 * SCALE - 1, y1 * SCALE - 1]
    rect = lambda x0, y0, x1, y1, r, fill: pen.rounded_rectangle(box(x0, y0, x1, y1), radius=r * SCALE, fill=fill)
    dot = lambda x, y, r, fill: pen.ellipse(box(x - r, y - r, x + r, y + r), fill=fill)

    rect(0, 0, 64, 64, 14, ORANGE)
    if not small:
        pen.line([32 * SCALE, 19 * SCALE, 32 * SCALE, 12 * SCALE], fill=DARK, width=3 * SCALE)
        dot(32, 10, 4.5, DARK)
    head = (9, 12, 55, 56) if small else (11, 18, 53, 54)
    rect(*head, 12, DARK)
    if small:
        dot(23, 30, 7.5, EYE)
        dot(41, 30, 7.5, EYE)
    else:
        rect(16, 23, 48, 48, 8, VISOR)
        dot(25, 33, 4.5, EYE)
        dot(39, 33, 4.5, EYE)
    pen.rounded_rectangle(box(0, 44, 64, 64), radius=14 * SCALE, fill=PAPER, corners=(False, False, True, True))
    if not small:
        for x1, y in ((50, 53), (38, 59)):
            rect(13, y - 1.25, x1, y + 1.25, 1.25, LINE)
    for x in (14, 50):
        dot(x, 45, 7 if small else 6, DARK)
    return image


def main() -> None:
    out = Path(__file__).parent / "icons"
    out.mkdir(exist_ok=True)
    for size in (16, 32, 48, 128):
        draw(small=size <= 16).resize((size, size), Image.LANCZOS).save(out / f"icon{size}.png")


if __name__ == "__main__":
    main()
