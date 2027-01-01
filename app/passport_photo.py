"""
Passport and visa photo: one photo is cut to the frame of a document
and stored at its print size, as a file for upload where the document
asks for one, and on a sheet for printing.

The picture itself is never changed: no face finding, no new
background, no retouching. Authorities refuse edited photos. The user
places the head between the guide lines; this module does the
arithmetic and writes the files. No GUI code here.

The documents are in assets/passport_documents.json. Each entry was
read on a page of the authority itself and names that page.
"""
import json
import math
import os
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from app.output_paths import get_output_dir, record_output, reserve_output_path

OUTPUT_SUBFOLDER = "passport photo"
MM_PER_INCH = 25.4
PRINT_DPI = 600       # the print file, when the photo has the pixels
MIN_PRINT_DPI = 300   # below this a print is not sharp: refused
SHEET_DPI = 300
PRINT_QUALITY = 95
MAX_ZOOM = 12.0
OWN_SIZE_MM = (15.0, 150.0)   # smallest and largest side of an own size
UPLOAD_QUALITIES = tuple(range(95, 35, -5))
UPLOAD_DEFAULT_PX = (300, 1200)  # the form names no pixel size: this range is used
UPLOAD_SIZE_STEPS = 8
# name on screen: (short side mm, long side mm, margin mm, gap mm)
SHEETS = {
    "10 x 15 cm (4 x 6 in)": (101.6, 152.4, 3.0, 2.0),
    "A4": (210.0, 297.0, 6.0, 2.0),
}
MARK_COLOUR = (120, 120, 120)
ACCEPT_LINE = "The office that receives the photo decides whether it accepts it."
# Why the tool only places, crops and sizes. Shown in the tab, in How to
# use and in the README (a test keeps the three the same). John approves
# the wording: change it here only.
# Shown for a common ID photo size, in place of a source.
ID_SIZE_LINE = "A common size. Ask the office that wants the photo for its own rules."
ID_GROUP = "id"
# No entry with a size for it: the Department of Foreign Affairs takes the picture itself.
PHILIPPINE_LINE = "Philippine passport: the photo is taken at the office."
# Where the head is measured from, in the words shown on the screen.
HEAD_TOPS = {"hair": "top of the hair to the chin", "head": "top of the head, not the hair, to the chin"}
WHY_TITLE = "Why no ready-made uniform or background change?"
WHY_TEXT = (
    "Visa and passport offices want a true photo of you, not an edited one. "
    "A photo with a ready-made uniform, suit or other added clothing, or with a changed background, is an edited photo. "
    "It can be refused. "
    "A refused photo can mean a new appointment, a delayed visa or passport, and for a seafarer a missed joining date. "
    "So this tool only places, crops and sizes your own photo. "
    "Wear your own uniform, suit or shirt for real, and stand in front of a plain light wall. "
    "Several of the official pages named in the list say it in plain words: the photo must not be altered."
)


class PassportPhotoError(Exception):
    """Something the user must know, as a whole sentence."""


@dataclass(frozen=True)
class Spec:
    """What one document asks for. A document that takes only a file
    has no size in mm (width_mm and height_mm are None)."""
    name: str
    width_mm: float | None
    height_mm: float | None
    head_mm: tuple | None = None
    upload: dict | None = None
    head_top: str | None = None    # "hair" or "head": where the authority measures from
    eyes_mm: tuple | None = None   # eyes, lowest and highest, from the bottom of the photo

    @property
    def has_print(self) -> bool:
        return self.width_mm is not None and self.height_mm is not None

    @property
    def aspect(self) -> float:
        """Width of the frame divided by its height."""
        if self.has_print:
            return self.width_mm / self.height_mm
        return self.upload["width_px"][0] / self.upload["height_px"][0]


# --- the list of documents ----------------------------------------------------

def documents_file() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "passport_documents.json"


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _pair(value, low=0.0) -> bool:
    return (isinstance(value, list) and len(value) == 2 and all(_number(v) for v in value)
            and low < value[0] <= value[1])


def check_documents(data) -> list[str]:
    """Every fault in the list of documents, in words. Empty = right."""
    problems = []
    docs = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(docs, list) or not docs:
        return ["documents: the list is missing or empty"]
    seen = set()
    for i, d in enumerate(docs):
        if not isinstance(d, dict):
            problems.append(f"entry {i}: not an entry")
            continue
        who = d.get("id") or f"entry {i}"
        group = d.get("group", "document")
        if group not in ("document", ID_GROUP):
            problems.append(f"{who}: group must be document or {ID_GROUP}")
            continue
        if group == ID_GROUP:
            # A common size: a name and a size, nothing else.
            for key in ("id", "name"):
                if not isinstance(d.get(key), str) or not d.get(key).strip():
                    problems.append(f"{who}: {key} is missing")
            if d.get("id") in seen:
                problems.append(f"{who}: id is used twice")
            seen.add(d.get("id"))
            for key in ("width_mm", "height_mm"):
                v = d.get(key)
                if not _number(v) or not OWN_SIZE_MM[0] <= v <= OWN_SIZE_MM[1]:
                    problems.append(f"{who}: {key} must be {OWN_SIZE_MM[0]:g} to {OWN_SIZE_MM[1]:g}")
            for key in ("source", "head_mm", "upload", "checked", "background",
                        "head_top", "eyes_mm", "print_rule", "also_source"):
                if d.get(key) is not None:
                    problems.append(f"{who}: an ID photo size has no {key}")
            continue
        for key in ("id", "name", "background", "checked"):
            if not isinstance(d.get(key), str) or not d.get(key).strip():
                problems.append(f"{who}: {key} is missing")
        if d.get("id") in seen:
            problems.append(f"{who}: id is used twice")
        seen.add(d.get("id"))
        if not isinstance(d.get("note", ""), str):
            problems.append(f"{who}: note must be text")
        source = d.get("source")
        if not isinstance(source, dict) or not all(isinstance(source.get(k), str) and source.get(k).strip()
                                                   for k in ("authority", "page", "url")):
            problems.append(f"{who}: source needs authority, page and url")
        elif not source["url"].startswith("https://"):
            problems.append(f"{who}: source url must start with https://")
        also = d.get("also_source")
        if also is not None and (not isinstance(also, dict)
                                 or not all(isinstance(also.get(k), str) and also.get(k).strip()
                                            for k in ("authority", "page", "url"))
                                 or not also["url"].startswith("https://")):
            problems.append(f"{who}: also_source needs authority, page and an https url")
        if not isinstance(d.get("print_rule", ""), str):
            problems.append(f"{who}: print_rule must be text")
        w, h = d.get("width_mm"), d.get("height_mm")
        upload = d.get("upload")
        has_size = w is not None or h is not None
        if has_size:
            for key, v in (("width_mm", w), ("height_mm", h)):
                if not _number(v) or not OWN_SIZE_MM[0] <= v <= OWN_SIZE_MM[1]:
                    problems.append(f"{who}: {key} must be {OWN_SIZE_MM[0]:g} to {OWN_SIZE_MM[1]:g}")
        head = d.get("head_mm")
        if head is not None and (not has_size or not _pair(head) or not _number(h) or head[1] >= h):
            problems.append(f"{who}: head_mm must be [smallest, largest], inside the height")
        if d.get("head_top") is not None and (d["head_top"] not in HEAD_TOPS or head is None):
            problems.append(f"{who}: head_top must be hair or head, and needs head_mm")
        eyes = d.get("eyes_mm")
        if eyes is not None and (not has_size or not _pair(eyes) or not _number(h) or eyes[1] >= h):
            problems.append(f"{who}: eyes_mm must be [lowest, highest] from the bottom, inside the height")
        if upload is not None:
            if not isinstance(upload, dict):
                problems.append(f"{who}: upload must be an entry")
                continue
            if not _number(upload.get("max_kb")) or upload["max_kb"] <= 0:
                problems.append(f"{who}: upload max_kb must be above 0")
            elif "min_kb" in upload and (not _number(upload["min_kb"]) or not 0 < upload["min_kb"] < upload["max_kb"]):
                problems.append(f"{who}: upload min_kb must be above 0 and under max_kb")
            if "max_compression" in upload and (not _number(upload["max_compression"])
                                                or upload["max_compression"] <= 1):
                problems.append(f"{who}: upload max_compression must be above 1")
            for key in ("width_px", "height_px"):
                if (key in upload or not has_size) and not _pair(upload.get(key)):
                    problems.append(f"{who}: upload {key} must be [smallest, largest]")
            if ("width_px" in upload) != ("height_px" in upload):
                problems.append(f"{who}: upload width_px and height_px go together")
        elif not has_size:
            problems.append(f"{who}: a size in mm or an upload rule is needed")
    return problems


def load_documents(path=None) -> list[dict]:
    """The documents of the authorities by name, then the common ID
    photo sizes in the order of the file. Raises PassportPhotoError when
    the file is missing or wrong."""
    path = Path(path) if path else documents_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PassportPhotoError("The list of documents cannot be read. Install the program again.") from e
    problems = check_documents(data)
    if problems:
        raise PassportPhotoError(f"The list of documents has a fault: {problems[0]}.")
    docs = data["documents"]
    return (sorted((d for d in docs if not is_id_size(d)), key=lambda d: d["name"].lower())
            + [d for d in docs if is_id_size(d)])


def is_id_size(doc: dict) -> bool:
    return doc.get("group") == ID_GROUP


def spec_of(doc: dict) -> Spec:
    head = tuple(float(v) for v in doc["head_mm"]) if doc.get("head_mm") else None
    eyes = tuple(float(v) for v in doc["eyes_mm"]) if doc.get("eyes_mm") else None
    return Spec(doc["name"], doc.get("width_mm"), doc.get("height_mm"), head, doc.get("upload"),
                doc.get("head_top"), eyes)


def head_words(head_top: str | None) -> str:
    """From where to where the head is measured, as the authority says it."""
    return HEAD_TOPS.get(head_top, "crown to chin")


def top_line_name(spec: Spec) -> str:
    """The name of the top guide line."""
    return "Top of hair" if spec.head_top == "hair" else "Top of head"


def print_rule(doc: dict) -> str:
    """A rule about the print itself that the user must see, or ""."""
    return doc.get("print_rule", "")


def upload_text(upload: dict) -> str:
    parts = []
    if "width_px" in upload:
        (w0, w1), (h0, h1) = upload["width_px"], upload["height_px"]
        parts.append(f"{w0:g} x {h0:g} px" if (w0, h0) == (w1, h1)
                     else f"{w0:g} to {w1:g} px wide, {h0:g} to {h1:g} px high")
    parts.append("JPG")
    parts.append(f"{upload['min_kb']:g} to {upload['max_kb']:g} KB" if "min_kb" in upload
                 else f"at most {upload['max_kb']:g} KB")
    if "max_compression" in upload:
        parts.append(f"compressed not more than {upload['max_compression']:g}:1")
    return ", ".join(parts)


def describe(doc: dict) -> str:
    """Size, head, background, upload rule, source and month checked.
    For a common ID photo size: the size and one line."""
    if is_id_size(doc):
        return f"Size: {doc['width_mm']:g} x {doc['height_mm']:g} mm.\n{ID_SIZE_LINE}"
    lines = []
    first = []
    if doc.get("width_mm") is not None:
        first.append(f"Size: {doc['width_mm']:g} x {doc['height_mm']:g} mm.")
    if doc.get("head_mm"):
        first.append(f"Head, {head_words(doc.get('head_top'))}: "
                     f"{doc['head_mm'][0]:g} to {doc['head_mm'][1]:g} mm.")
    elif doc.get("width_mm") is not None:
        first.append("Head height: not stated.")
    if doc.get("eyes_mm"):
        first.append(f"Eyes: {doc['eyes_mm'][0]:g} to {doc['eyes_mm'][1]:g} mm from the bottom.")
    if first:
        lines.append(" ".join(first))
    lines.append(f"Background: {doc['background']}. {doc.get('note', '')}".strip())
    if doc.get("upload"):
        lines.append(f"File for upload: {upload_text(doc['upload'])}.")
    sources = [doc["source"]] + ([doc["also_source"]] if doc.get("also_source") else [])
    named = "; ".join(f"{s['authority']}, {s['page']}" for s in sources)
    lines.append(f"Source: {named}. Checked {doc['checked']}.")
    return "\n".join(lines)


# --- own size -----------------------------------------------------------------

def _mm(text, what: str) -> float:
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise PassportPhotoError(f"{what} must be a number in mm, for example 35.") from None
    if not math.isfinite(value):
        raise PassportPhotoError(f"{what} must be a number in mm, for example 35.")
    return value


def own_size(width, height, head_min="", head_max="") -> Spec:
    """The user's own size, typed in mm. Head height is optional."""
    low, high = OWN_SIZE_MM
    w, h = _mm(width, "Width"), _mm(height, "Height")
    for what, v in (("Width", w), ("Height", h)):
        if not low <= v <= high:
            raise PassportPhotoError(f"{what} must be from {low:g} to {high:g} mm.")
    head = None
    head_min, head_max = str(head_min).strip(), str(head_max).strip()
    if head_min or head_max:
        if not (head_min and head_max):
            raise PassportPhotoError("Type both head heights, the smallest and the largest, or leave both empty.")
        a, b = _mm(head_min, "Head height"), _mm(head_max, "Head height")
        if a <= 0 or b < a:
            raise PassportPhotoError("Head height: the first number must be above 0 and not above the second.")
        if b >= h:
            raise PassportPhotoError(f"The head height must be under the height of the photo ({h:g} mm).")
        head = (a, b)
    return Spec(f"Own size {w:g} x {h:g} mm", w, h, head)


# --- the arithmetic -------------------------------------------------------------

def mm_to_px(mm: float, dpi: float) -> int:
    return max(1, round(mm / MM_PER_INCH * dpi))


def crop_box(img_size, aspect: float, cx: float, cy: float, zoom: float) -> tuple:
    """The part of the photo inside the frame, in the photo's own pixels
    (left, top, right, bottom). At zoom 1 the frame is as large as the
    photo allows. The frame never leaves the photo: it is always filled."""
    iw, ih = img_size
    zoom = min(max(zoom, 1.0), MAX_ZOOM)
    if iw / ih > aspect:
        h = ih / zoom
        w = h * aspect
    else:
        w = iw / zoom
        h = w / aspect
    left = min(max(cx - w / 2, 0), iw - w)
    top = min(max(cy - h / 2, 0), ih - h)
    return (left, top, left + w, top + h)


def guide_lines(spec: Spec) -> tuple | None:
    """Where the lines go, as parts of the frame height from the top:
    (top of head, chin of the smallest head, chin of the largest head).
    None when the document names no head height."""
    if not spec.head_mm or not spec.has_print:
        return None
    low, high = spec.head_mm
    crown = max(2.0, (spec.height_mm - high) * 0.3)
    crown = min(crown, spec.height_mm - high)
    return (crown / spec.height_mm, (crown + low) / spec.height_mm, (crown + high) / spec.height_mm)


def place_words(spec: Spec | None) -> str:
    """What to do with the photo in the frame: with lines or without."""
    return ("Put the head between the lines." if spec is not None and guide_lines(spec)
            else "Put the face in the middle.")


def eye_lines(spec: Spec) -> tuple | None:
    """The band for the eyes, as parts of the frame height from the top:
    (highest, lowest). None when the document names no eye height."""
    if not spec.eyes_mm or not spec.has_print:
        return None
    low, high = spec.eyes_mm
    return (1 - high / spec.height_mm, 1 - low / spec.height_mm)


def _advice(img_size, aspect: float, need_w: float, need_h: float) -> str:
    """What helps when the part in the frame is too small: zooming out
    only when the whole photo has the pixels."""
    left, top, right, bottom = crop_box(img_size, aspect, 0, 0, 1.0)
    if right - left + 0.5 >= need_w and bottom - top + 0.5 >= need_h:
        return "Zoom out, or use a larger photo."
    return "Use a larger photo."


def print_plan(box, spec: Spec, img_size) -> tuple:
    """(width px, height px, dpi) of the print file. 600 dpi when the
    part in the frame has the pixels; otherwise its real dpi, never
    enlarged. Under 300 dpi it is refused."""
    have_w = box[2] - box[0]
    dpi = min(PRINT_DPI, math.floor(have_w / (spec.width_mm / MM_PER_INCH) + 1e-6))
    if dpi < MIN_PRINT_DPI:
        need = mm_to_px(spec.width_mm, MIN_PRINT_DPI)
        raise PassportPhotoError(
            f"The part of the photo in the frame is too small to print: it is {round(have_w)} px wide, "
            f"and {spec.width_mm:g} mm needs at least {need} px. "
            + _advice(img_size, spec.aspect, need, 0))
    return (mm_to_px(spec.width_mm, dpi), mm_to_px(spec.height_mm, dpi), dpi)


def render(img: Image.Image, box, size) -> Image.Image:
    """The part `box` of the photo at `size` pixels."""
    return img.convert("RGB").resize(size, Image.LANCZOS, box=tuple(box), reducing_gap=3.0)


def jpeg_bytes(img: Image.Image, quality: int, dpi: int | None = None) -> bytes:
    """A JPG with no details inside: no place, no camera, nothing."""
    buf = BytesIO()
    extra = {"dpi": (dpi, dpi)} if dpi else {}
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True, **extra)
    return buf.getvalue()


# --- the file for upload --------------------------------------------------------

def _upload_sizes(spec: Spec) -> list[tuple]:
    """Allowed pixel sizes with the shape of the frame, largest first."""
    up = spec.upload
    if "width_px" in up:
        (w0, w1), (h0, h1) = up["width_px"], up["height_px"]
    else:
        low, high = UPLOAD_DEFAULT_PX
        (w0, w1), (h0, h1) = (low, high), (low, high)
    step = max(1, (h1 - h0) // UPLOAD_SIZE_STEPS)
    sizes = []
    for h in list(range(int(h1), int(h0) - 1, -step)) + [int(h0)]:
        w = round(h * spec.aspect)
        if w0 <= w <= w1 and (w, h) not in sizes:
            sizes.append((w, h))
    return sizes


def fit_upload(img: Image.Image, box, spec: Spec) -> dict:
    """The file for upload: quality is stepped down first, then the
    pixel size, inside what the document allows. Never enlarged.
    Returns {"data", "width", "height", "quality"}."""
    up = spec.upload
    max_bytes = up["max_kb"] * 1024
    min_bytes = up.get("min_kb", 0) * 1024
    sizes = _upload_sizes(spec)
    if not sizes:
        raise PassportPhotoError("The frame does not have the shape of the file this document asks for.")
    have_w, have_h = box[2] - box[0], box[3] - box[1]
    fitting = [s for s in sizes if s[0] <= have_w + 0.5 and s[1] <= have_h + 0.5]
    if not fitting:
        w, h = sizes[-1]
        raise PassportPhotoError(
            f"The file for upload was not made: it needs at least {w} x {h} px, and the part of the photo "
            f"in the frame is {round(have_w)} x {round(have_h)} px. "
            + _advice(img.size, spec.aspect, w, h))
    too_small = too_compressed = False
    for size in fitting:
        picture = render(img, box, size)
        # Not compressed more than the document allows: a floor for this pixel size.
        floor = size[0] * size[1] * 3 / up["max_compression"] if "max_compression" in up else 0
        for quality in UPLOAD_QUALITIES:
            data = jpeg_bytes(picture, quality)
            if len(data) > max_bytes:
                continue
            if len(data) < max(min_bytes, floor):
                if quality == UPLOAD_QUALITIES[0]:
                    data = _best_jpeg(picture)
                    if max(min_bytes, floor) <= len(data) <= max_bytes:
                        return {"data": data, "width": size[0], "height": size[1], "quality": 100}
                if floor > min_bytes:
                    too_compressed = True   # a smaller pixel size has a lower floor: try it
                else:
                    too_small = True
                break  # lower quality is smaller still
            return {"data": data, "width": size[0], "height": size[1], "quality": quality}
        if too_small:
            break
    if too_compressed and not too_small:
        raise PassportPhotoError(
            f"The file for upload was not made: the document does not take a file compressed more than "
            f"{up['max_compression']:g}:1, and this photo cannot be stored that large under "
            f"{up['max_kb']:g} KB. Use a photo with more detail.")
    if too_small:
        raise PassportPhotoError(
            f"The file for upload was not made: this photo gives a file under the {up['min_kb']:g} KB "
            f"the document asks for. Use a photo with more detail.")
    raise PassportPhotoError(
        f"The file for upload was not made: this photo cannot be brought under {up['max_kb']:g} KB "
        f"at the pixel size the document asks for.")


def _best_jpeg(picture: Image.Image) -> bytes:
    buf = BytesIO()
    picture.save(buf, format="JPEG", quality=100, subsampling=0)
    return buf.getvalue()


# --- the print sheet ----------------------------------------------------------

def sheet_layout(sheet: str, width_mm: float, height_mm: float, dpi: int = SHEET_DPI) -> dict:
    """As many copies as fit on the sheet, upright or sideways sheet,
    with a margin and a gap. Returns size (px), photo (px), positions
    (left, top of each copy), cols, rows, margin, gap, dpi."""
    short_mm, long_mm, margin_mm, gap_mm = SHEETS[sheet]
    pw, ph = mm_to_px(width_mm, dpi), mm_to_px(height_mm, dpi)
    margin, gap = mm_to_px(margin_mm, dpi), mm_to_px(gap_mm, dpi)
    short, long = mm_to_px(short_mm, dpi), mm_to_px(long_mm, dpi)
    best = None
    for size in ((short, long), (long, short)):
        cols = max(0, (size[0] - 2 * margin + gap) // (pw + gap))
        rows = max(0, (size[1] - 2 * margin + gap) // (ph + gap))
        if best is None or cols * rows > best[1] * best[2]:
            best = (size, cols, rows)
    size, cols, rows = best
    if cols * rows == 0:
        raise PassportPhotoError(f"A photo of {width_mm:g} x {height_mm:g} mm does not fit on the sheet {sheet}.")
    x0 = (size[0] - (cols * pw + (cols - 1) * gap)) // 2
    y0 = (size[1] - (rows * ph + (rows - 1) * gap)) // 2
    positions = [(x0 + c * (pw + gap), y0 + r * (ph + gap)) for r in range(rows) for c in range(cols)]
    return {"size": size, "photo": (pw, ph), "positions": positions, "cols": cols, "rows": rows,
            "margin": margin, "gap": gap, "dpi": dpi}


def make_sheet(photo: Image.Image, layout: dict) -> Image.Image:
    """The white sheet with the copies and thin cut marks at the corners
    of each copy (in the gaps and margins, never on a photo)."""
    sheet = Image.new("RGB", layout["size"], (255, 255, 255))
    pw, ph = layout["photo"]
    copy = photo.convert("RGB")
    if copy.size != (pw, ph):
        copy = copy.resize((pw, ph), Image.LANCZOS, reducing_gap=3.0)
    draw = ImageDraw.Draw(sheet)
    reach = layout["gap"] - 2   # a mark ends short of the next copy
    for x, y in layout["positions"]:
        right, bottom = x + pw - 1, y + ph - 1
        for cx, cy, dx, dy in ((x, y, -1, -1), (right, y, 1, -1), (x, bottom, -1, 1), (right, bottom, 1, 1)):
            draw.line((cx, cy + dy * 2, cx, cy + dy * reach), fill=MARK_COLOUR, width=1)
            draw.line((cx + dx * 2, cy, cx + dx * reach, cy), fill=MARK_COLOUR, width=1)
    for x, y in layout["positions"]:
        sheet.paste(copy, (x, y))
    return sheet


# --- the files ------------------------------------------------------------------

def _discard(path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def save_results(original_path: str, img: Image.Image, box, spec: Spec, sheet: str) -> dict:
    """Writes the results into the folder "passport photo" beside the
    original: the print photo, the file for upload (when the document
    has a rule for it) and the print sheet. Never overwrites: a taken
    name gets " (2)", " (3)" ... Returns {"folder", "files", "notes"};
    each file is {"kind", "path", "text"}. An upload file that cannot be
    made is told in "notes"; the other files are still saved."""
    plan = print_plan(box, spec, img.size) if spec.has_print else None  # refused before anything is written
    layout = sheet_layout(sheet, spec.width_mm, spec.height_mm) if spec.has_print else None
    stem = Path(original_path).stem
    files, notes, written = [], [], []

    def write(kind, name, data, text):
        path = reserve_output_path(out_dir, f"{stem} {name}", ".jpg")
        written.append(path)
        path.write_bytes(data)
        record_output(path)
        files.append({"kind": kind, "path": path, "text": text})

    try:
        out_dir = get_output_dir(original_path, OUTPUT_SUBFOLDER)
        if plan:
            w, h, dpi = plan
            printed = render(img, box, (w, h))
            size_name = f"{spec.width_mm:g}x{spec.height_mm:g} mm"
            write("print", f"photo {size_name}", jpeg_bytes(printed, PRINT_QUALITY, dpi),
                  f"{spec.width_mm:g} x {spec.height_mm:g} mm, {w} x {h} px, {dpi} dpi")
        if spec.upload:
            try:
                made = fit_upload(img, box, spec)
            except PassportPhotoError as e:
                notes.append(str(e))
            else:
                write("upload", f"for upload {made['width']}x{made['height']} px", made["data"],
                      f"{made['width']} x {made['height']} px, {math.ceil(len(made['data']) / 1024)} KB")
        if plan:
            page = make_sheet(printed, layout)
            copies = len(layout["positions"])
            write("sheet", f"print sheet {sheet.split(' (')[0]}", jpeg_bytes(page, PRINT_QUALITY, layout["dpi"]),
                  f"{copies} {'copy' if copies == 1 else 'copies'} on {sheet}, print at 100 %")
    except OSError as e:
        for path in written:
            _discard(path)
        folder = Path(original_path).parent
        raise PassportPhotoError(
            f"The folder \"{folder}\" cannot be written. Copy the photo to a folder of your own, "
            f"for example Pictures, and open it from there.") from e
    except Exception:
        for path in written:
            _discard(path)
        raise
    return {"folder": out_dir, "files": files, "notes": notes}
