"""Renders assets/app-icon.svg into assets/app-icon-512.png and
assets/app.ico (16, 24, 32, 48, 64, 128, 256 px).

Needs cairosvg and Pillow (not needed to run the app):
    python tools/make_icon.py
Each size is drawn from the vector on its own, so the small sizes stay
sharp instead of being a shrunken copy of the large one.
"""
import io
from pathlib import Path

import cairosvg
from PIL import Image

ASSETS = Path(__file__).resolve().parent.parent / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int) -> Image.Image:
    png = cairosvg.svg2png(url=str(ASSETS / "app-icon.svg"), output_width=size, output_height=size)
    return Image.open(io.BytesIO(png)).convert("RGBA")


def main() -> None:
    render(512).save(ASSETS / "app-icon-512.png")
    images = [render(s) for s in SIZES]
    images[-1].save(ASSETS / "app.ico", format="ICO", sizes=[(s, s) for s in SIZES],
                    append_images=images[:-1])


if __name__ == "__main__":
    main()
