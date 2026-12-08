"""Makes the "carmen Resizer" header pictures in assets/logo, and the
small icon pictures of the installer in assets/installer.

The given logo (C mark + the word "carmen") is taken over unchanged from
carmen-logo-on-teal.svg / carmen-logo-on-light.svg. Only the word
"Resizer" is added beside it, in Nunito Medium (weight 500), as outlines,
at the same size and place as "PDF" in carmen-pdf-header-on-teal.svg.

Needs fonttools, uharfbuzz, cairosvg and Pillow (not needed to run the
app), and the Nunito font file from the official Google Fonts repository
(github.com/google/fonts, folder ofl/nunito, SIL Open Font Licence):

    python tools/make_header.py "path/to/Nunito[wght].ttf"

The font file itself is not kept in this repo and not shipped: the app
shows the finished pictures.
"""
import io
import re
import sys
from pathlib import Path

LOGO_DIR = Path(__file__).resolve().parent.parent / "assets" / "logo"
WORD = "Resizer"

# Measured from carmen-pdf-header-on-teal.svg: "PDF" is Nunito Medium at
# 100 units per em, its baseline at y = 84 and its start at x = 491; the
# picture ends 9.5 units after the last letter. The logo alone is 110 high.
FONT_SIZE = 100.0
BASELINE_Y = 84.0
START_X = 491.0
END_MARGIN = 9.5
HEIGHT = 110

# Heights in pixels of the pictures the app shows: 30 px at 100 % screen
# scaling, and the same at 125, 134, 150, 175, 200, 225, 250 and 300 %.
# Both neighbours are made where the scaling gives a half pixel.
PNG_HEIGHTS = (30, 37, 38, 40, 45, 52, 53, 60, 67, 68, 75, 90)
WIDE_PNG = 1200  # one large picture of each, for use elsewhere
INSTALLER_ICON_SIZES = (55, 69, 83, 110, 138)


def word_path(font_file: str) -> tuple[str, float]:
    """The outlines of WORD as one SVG path, and the x where it ends."""
    import uharfbuzz as hb
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    font = TTFont(font_file)
    if "fvar" in font:
        font = instantiateVariableFont(font, {"wght": 500})
    data = io.BytesIO()
    font.save(data)
    hb_font = hb.Font(hb.Face(data.getvalue()))
    buf = hb.Buffer()
    buf.add_str(WORD)
    buf.guess_segment_properties()
    hb.shape(hb_font, buf)  # the font's own letter spacing and kerning

    k = FONT_SIZE / font["head"].unitsPerEm
    glyphs = font.getGlyphSet()
    order = font.getGlyphOrder()
    pen = SVGPathPen(glyphs, ntos=lambda v: f"{round(v, 2):g}")
    x = 0.0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        at = START_X + (x + pos.x_offset) * k
        glyphs[order[info.codepoint]].draw(
            TransformPen(pen, (k, 0, 0, -k, at, BASELINE_Y - pos.y_offset * k)))
        x += pos.x_advance
    return pen.getCommands(), START_X + x * k


def build_svg(logo_svg: str, path_d: str, end_x: float, fill: str) -> str:
    """The given logo with the word added. Every drawing part of the
    logo is copied as it is; the file's note about its own origin
    (metadata) is left out, because this is a new file."""
    m = re.fullmatch(r'(<svg [^>]*?) width="473" height="110" viewBox="0 0 473 110"([^>]*)>(.*)</svg>\s*',
                     logo_svg, flags=re.S)
    assert m, "the logo file is not the one this tool was made for"
    body = re.sub(r"<metadata>.*?</metadata>", "", m.group(3), flags=re.S)
    assert "<path" in body and "<circle" in body and "metadata" not in body
    tail = m.group(2).replace(' xmlns:c2pa="http://c2pa.org/manifest"', "")
    width = int(-(-(end_x + END_MARGIN) // 1))
    return (f'{m.group(1)} width="{width}" height="{HEIGHT}" viewBox="0 0 {width} {HEIGHT}"{tail}>'
            f'{body}<path d="{path_d}" fill="{fill}"/></svg>\n')


def main() -> None:
    import cairosvg
    from PIL import Image

    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path_d, end_x = word_path(sys.argv[1])
    for ground, fill in (("teal", "#FFFFFF"), ("light", "#00695C")):
        logo = (LOGO_DIR / f"carmen-logo-on-{ground}.svg").read_text(encoding="utf-8")
        assert f'fill="{fill}"' in logo
        svg = build_svg(logo, path_d, end_x, fill)
        name = f"carmen-resizer-header-on-{ground}"
        (LOGO_DIR / f"{name}.svg").write_text(svg, encoding="utf-8", newline="\n")
        # Each size is drawn from the outlines on its own, so it is sharp.
        cairosvg.svg2png(bytestring=svg.encode(), write_to=str(LOGO_DIR / f"{name}-{WIDE_PNG}w.png"),
                         output_width=WIDE_PNG)
        for h in PNG_HEIGHTS:
            png = cairosvg.svg2png(bytestring=svg.encode(), output_height=h)
            img = Image.open(io.BytesIO(png)).convert("RGBA")
            assert img.height == h
            img.save(LOGO_DIR / f"{name}-h{h}.png", optimize=True)
        print(name, "ends at", round(end_x, 2))
    # The small picture at the top right of the installer's pages (white
    # background): the given light icon, as BMP, for 100 % to 250 % screens.
    out = LOGO_DIR.parent / "installer"
    out.mkdir(exist_ok=True)
    for size in INSTALLER_ICON_SIZES:
        png = cairosvg.svg2png(url=str(LOGO_DIR / "carmen-icon-light.svg"), output_width=size, output_height=size)
        flat = Image.new("RGBA", (size, size), (255, 255, 255, 255))
        flat.alpha_composite(Image.open(io.BytesIO(png)).convert("RGBA"))
        flat.convert("RGB").save(out / f"carmen-icon-light-{size}.bmp")


if __name__ == "__main__":
    main()
