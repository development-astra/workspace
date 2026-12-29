"""Generate the placeholder Astra Tasks logos.

The real artwork (specification section 8.1) has not been supplied yet. These
stand-ins keep step 2 buildable: they are the right size, come in the two
variants the theme switch needs, and are deliberately plain so nobody mistakes
one for the finished mark.

Replacing them is a file copy. Nothing in the templates or CSS refers to
anything but the two filenames.

    python tools/make_placeholder_logo.py

Needs Pillow, which is NOT a project dependency: this script runs by hand, not
in the application or in CI.
"""

from __future__ import annotations

import pathlib

from PIL import Image, ImageDraw, ImageFont

# Section 8.1: the supplied artwork is 213 by 87.
WIDTH, HEIGHT = 213, 87

NAVY = (0, 3, 38, 255)
WHITE = (255, 255, 255, 255)
GOLD = (255, 198, 39, 255)

OUT_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "static" / "brand"

FONT_CANDIDATES = [
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def star_points(cx: float, cy: float, outer: float, inner: float, points: int = 5):
    """A simple five-pointed star, point upwards."""
    import math

    result = []
    for index in range(points * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.pi / points * index - math.pi / 2
        result.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return result


def draw_logo(text_color: tuple[int, int, int, int]) -> Image.Image:
    image = Image.new("RGBA", (WIDTH * 4, HEIGHT * 4), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Gold star on the left, the same in both variants.
    draw.polygon(star_points(72, 150, 56, 23), fill=GOLD)

    word_font = load_font(76)
    draw.text((150, 108), "ASTRA", font=word_font, fill=text_color)

    hint_font = load_font(30)
    draw.text((152, 196), "placeholder logo", font=hint_font, fill=text_color)

    return image.resize((WIDTH, HEIGHT), Image.LANCZOS)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Section 8.1: white lettering for dark surfaces, navy for light ones.
    draw_logo(WHITE).save(OUT_DIR / "astra-logo-night.png")
    draw_logo(NAVY).save(OUT_DIR / "astra-logo-day.png")

    # Favicon: the star alone, cropped from the mark (section 8.1).
    favicon = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(favicon).polygon(star_points(128, 132, 118, 48), fill=GOLD)
    favicon.save(OUT_DIR / "favicon.png")
    favicon.resize((32, 32), Image.LANCZOS).save(
        OUT_DIR / "favicon.ico", sizes=[(16, 16), (32, 32)]
    )

    for name in ("astra-logo-night.png", "astra-logo-day.png", "favicon.png", "favicon.ico"):
        path = OUT_DIR / name
        print(f"wrote {path.relative_to(OUT_DIR.parents[3])} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
