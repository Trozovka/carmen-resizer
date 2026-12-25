"""
Photo crop/resize/target-size logic. No GUI code here so it can be
unit-tested directly against generated sample images.
"""
import os
import struct
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps


class UnsupportedImageError(Exception):
    """Raised when a file can't be opened/decoded as an image."""


@dataclass
class CropBox:
    left: int
    top: int
    right: int
    bottom: int

    def normalized(self, img_width: int, img_height: int) -> "CropBox":
        left, right = sorted((self.left, self.right))
        top, bottom = sorted((self.top, self.bottom))
        left = max(0, min(left, img_width))
        right = max(0, min(right, img_width))
        top = max(0, min(top, img_height))
        bottom = max(0, min(bottom, img_height))
        return CropBox(left, top, right, bottom)

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def is_degenerate(self) -> bool:
        return self.width < 2 or self.height < 2


def cannot_read_message(path: str) -> str:
    """What to say about a file that cannot be read as a photo."""
    name = Path(path).name
    if Path(path).suffix.lower() in (".heic", ".heif"):
        return (f"'{name}' is a HEIC photo (the iPhone format). This program cannot read HEIC. "
                f"Save it as JPG first, then choose the JPG.")
    return f"'{name}' cannot be read as a photo. This program reads JPG and PNG photos."


def load_image(path: str) -> Image.Image:
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)  # respect camera-rotation EXIF tag
        img.load()
    except Exception as e:
        raise UnsupportedImageError(cannot_read_message(path)) from e

    if img.mode not in ("RGB", "L"):
        if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
            # A see-through part becomes white, as on paper (JPEG has no see-through).
            rgba = img.convert("RGBA")
            img = Image.new("RGB", rgba.size, (255, 255, 255))
            img.paste(rgba, mask=rgba.getchannel("A"))
        else:
            img = img.convert("RGB")
    return img


def has_see_through(path: str) -> bool:
    """True when the photo file has clear (see-through) parts. They
    become white in a new file (load_image)."""
    try:
        with Image.open(path) as img:
            if img.mode not in ("RGBA", "LA", "PA") and "transparency" not in img.info:
                return False
            return img.convert("RGBA").getchannel("A").getextrema()[0] < 255
    except Exception:
        return False


def crop_image(img: Image.Image, box: CropBox) -> Image.Image:
    box = box.normalized(img.width, img.height)
    if box.is_degenerate():
        return img
    return img.crop((box.left, box.top, box.right, box.bottom))


def resize_max_dimension(img: Image.Image, max_dim: int) -> Image.Image:
    if not max_dim:
        return img
    w, h = img.size
    longest = max(w, h)
    if longest <= max_dim:
        return img
    scale = max_dim / longest
    new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return img.resize(new_size, Image.LANCZOS)


# --- the place where a photo was taken ------------------------------------
# A photo sent ashore must not carry the ship's position. Every photo the
# program writes goes out without the GPS part of its EXIF, and keeps the
# date it was taken. A photo copied as it is keeps its picture bytes and
# all other details: only the GPS part is cut out of the EXIF. A photo
# stored again gets only the date details (the picture is already turned
# the right way up, so it needs no turn mark).

_GPS_IFD_TAG = 0x8825
_EXIF_IFD_TAG = 0x8769
_TIFF_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
# Date and time taken: DateTime in the first part; DateTimeOriginal,
# DateTimeDigitized, their time zones and fractions of a second in the Exif part.
_DATE_TAGS = (0x0132,)
_EXIF_DATE_TAGS = (0x9003, 0x9004, 0x9010, 0x9011, 0x9012, 0x9290, 0x9291, 0x9292)
_EXIF_HEADER = b"Exif\x00\x00"
_XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"


def _tiff_without_gps(tiff: bytes) -> bytes:
    """The EXIF (TIFF) block with its GPS part blanked and the pointer to
    it taken out of the first directory. Same length, so no other offset
    moves. Raises ValueError when the block cannot be read."""
    if tiff[:2] == b"II":
        end = "<"
    elif tiff[:2] == b"MM":
        end = ">"
    else:
        raise ValueError("not an EXIF block")
    out = bytearray(tiff)

    def u16(at):
        if at < 0 or at + 2 > len(out):
            raise ValueError("EXIF block cut short")
        return struct.unpack_from(end + "H", out, at)[0]

    def u32(at):
        if at < 0 or at + 4 > len(out):
            raise ValueError("EXIF block cut short")
        return struct.unpack_from(end + "I", out, at)[0]

    def blank(start, stop):
        if start < 8 or stop > len(out) or start > stop:
            raise ValueError("EXIF offset out of the block")
        out[start:stop] = bytes(stop - start)

    if u16(2) != 42:
        raise ValueError("not an EXIF block")
    ifd0 = u32(4)
    count = u16(ifd0)
    u32(ifd0 + 2 + 12 * count)  # the whole first directory is inside the block
    for i in range(count):
        entry = ifd0 + 2 + 12 * i
        if u16(entry) != _GPS_IFD_TAG:
            continue
        gps = u32(entry + 8)
        gps_count = u16(gps)
        for k in range(gps_count):
            g = gps + 2 + 12 * k
            size = _TIFF_TYPE_SIZES.get(u16(g + 2), 1) * u32(g + 4)
            if size > 4:
                at = u32(g + 8)
                blank(at, at + size)
        blank(gps, gps + 2 + 12 * gps_count + 4)
        # Take the pointer out of the first directory: the entries after
        # it and the link to the next directory move up one place.
        tail_start, tail_stop = entry + 12, ifd0 + 2 + 12 * count + 4
        out[entry:tail_stop - 12] = out[tail_start:tail_stop]
        out[tail_stop - 12:tail_stop] = bytes(12)
        struct.pack_into(end + "H", out, ifd0, count - 1)
        break
    return bytes(out)


def _jpeg_without_gps(data: bytes) -> bytes:
    """The JPEG file with the GPS part cut out of its EXIF and any XMP
    block that holds a position left out. The picture data is not
    touched. An EXIF block that cannot be read is left out whole."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(data[:2])
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            raise ValueError("JPEG damaged")
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte
            out.append(0xFF)
            at += 1
            continue
        if marker == 0xDA or 0xD0 <= marker <= 0xD9 or marker == 0x01:
            break  # the picture data starts: the rest is copied as it is
        length = struct.unpack_from(">H", data, at + 2)[0]
        segment = data[at:at + 2 + length]
        if length < 2 or len(segment) != 2 + length:
            raise ValueError("JPEG damaged")
        payload = segment[4:]
        if marker == 0xE1 and payload.startswith(_EXIF_HEADER):
            try:
                segment = segment[:4] + _EXIF_HEADER + _tiff_without_gps(payload[len(_EXIF_HEADER):])
            except ValueError:
                segment = b""  # cannot be read: left out, so no position can stay in it
        elif marker == 0xE1 and b"GPS" in payload and (payload.startswith(_XMP_HEADER) or payload.startswith(b"http://ns.adobe.com/xmp/extension/")):
            segment = b""
        out += segment
        at += 2 + length
    out += data[at:]
    return bytes(out)


def _png_without_gps(data: bytes) -> bytes:
    """The PNG file with the GPS part cut out of its EXIF chunk, and text
    chunks that carry EXIF or a position left out. The picture data is
    not touched."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    out = bytearray(data[:8])
    at = 8
    while at + 12 <= len(data):
        length = struct.unpack_from(">I", data, at)[0]
        kind = data[at + 4:at + 8]
        body = data[at + 8:at + 8 + length]
        if len(body) != length:
            raise ValueError("PNG damaged")
        chunk = data[at:at + 12 + length]
        if kind == b"eXIf":
            try:
                body = _tiff_without_gps(body)
                chunk = (struct.pack(">I", length) + kind + body
                         + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))
            except ValueError:
                chunk = b""
        elif kind in (b"tEXt", b"zTXt", b"iTXt"):
            keyword = body.split(b"\x00", 1)[0].lower()
            if b"exif" in keyword or b"app1" in keyword or (b"xmp" in keyword and b"GPS" in body):
                chunk = b""
        out += chunk
        at += 12 + length
        if kind == b"IEND":
            break
    out += data[at:]
    return bytes(out)


def copy_without_position(src: str, dst) -> int:
    """Copies the photo src to dst without the place where it was taken.
    The picture itself is not stored again. Returns the size written.
    src is only read."""
    with open(src, "rb") as f:
        data = f.read()
    try:
        if data[:2] == b"\xff\xd8":
            data = _jpeg_without_gps(data)
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            data = _png_without_gps(data)
    except (ValueError, struct.error):
        raise UnsupportedImageError(cannot_read_message(src))
    # Second look, with the picture library itself: no file leaves with a
    # position, whatever its layout or kind.
    if _holds_position(data):
        if data[:2] == b"\xff\xd8":
            data = _jpeg_without_details(data)
        if _holds_position(data):
            raise UnsupportedImageError(
                "This photo holds a GPS position that cannot be taken out of this kind of file. Save it as JPG first.")
    with open(dst, "wb") as f:
        f.write(data)
    return len(data)


def _holds_position(data: bytes) -> bool:
    """True when the picture library finds a GPS part in the photo's details."""
    import io
    try:
        with Image.open(io.BytesIO(data)) as im:
            exif = im.getexif()
            return _GPS_IFD_TAG in exif or bool(exif.get_ifd(_GPS_IFD_TAG))
    except Exception:
        return False


def _jpeg_without_details(data: bytes) -> bytes:
    """The JPEG file with every details block (EXIF and XMP) left out. The
    picture data is not touched. Used only when the GPS part could not be
    cut out on its own."""
    out = bytearray(data[:2])
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            break
        marker = data[at + 1]
        if marker == 0xFF:
            out.append(0xFF)
            at += 1
            continue
        if marker == 0xDA or 0xD0 <= marker <= 0xD9 or marker == 0x01:
            break
        length = struct.unpack_from(">H", data, at + 2)[0]
        if marker != 0xE1:
            out += data[at:at + 2 + length]
        at += 2 + length
    out += data[at:]
    return bytes(out)


def date_only_exif(path: str) -> bytes | None:
    """The EXIF to put into a photo stored again: only the date and time
    it was taken, from the original. None when the original has none."""
    try:
        with Image.open(path) as src:
            old = src.getexif()
            old_sub = old.get_ifd(_EXIF_IFD_TAG)
    except Exception:
        return None
    new = Image.Exif()
    for tag in _DATE_TAGS:
        if old.get(tag):
            new[tag] = old[tag]
    sub = {tag: old_sub[tag] for tag in _EXIF_DATE_TAGS if old_sub.get(tag)}
    if sub:
        new.get_ifd(_EXIF_IFD_TAG).update(sub)
    if not len(new) and not sub:
        return None
    return new.tobytes()


def _encode_jpeg(img: Image.Image, quality: int, exif: bytes | None = None) -> bytes:
    buf = BytesIO()
    extra = {"exif": exif} if exif else {}
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True, **extra)
    return buf.getvalue()


def _encode_png(img: Image.Image, exif: bytes | None = None) -> bytes:
    buf = BytesIO()
    extra = {"exif": exif} if exif else {}
    img.save(buf, format="PNG", optimize=True, **extra)
    return buf.getvalue()


def encode_to_target(img: Image.Image, target_bytes: float | None = None,
                     max_dimension: int | None = None, exif: bytes | None = None) -> tuple[bytes, dict]:
    """
    img as JPEG bytes. If target_bytes is set, iteratively lowers JPEG
    quality (90 down to 20), then shrinks dimensions by 15% at a time and
    retries the quality sweep, until the data is at or under target_bytes
    (or dimensions bottom out at 100px, whichever comes first).

    Returns (data, {"width", "height", "quality"}) of the best found.
    """
    current = resize_max_dimension(img, max_dimension) if max_dimension else img

    if not target_bytes:
        return _encode_jpeg(current, quality=90, exif=exif), {"width": current.width, "height": current.height, "quality": 90}

    quality_steps = list(range(90, 19, -5))  # 90, 85, ..., 20
    best_data, best_w, best_h, best_q = None, current.width, current.height, quality_steps[-1]

    while True:
        for q in quality_steps:
            data = _encode_jpeg(current, quality=q, exif=exif)
            best_data, best_w, best_h, best_q = data, current.width, current.height, q
            if len(data) <= target_bytes:
                break

        if best_data is not None and len(best_data) <= target_bytes:
            break

        longest = max(current.size)
        if longest <= 100:
            break  # can't reasonably shrink further; return the smallest we found

        current = resize_max_dimension(current, int(longest * 0.85))

    return best_data, {"width": best_w, "height": best_h, "quality": best_q}


def save_to_target_mb(
    img: Image.Image,
    out_path: str,
    target_mb: float | None = None,
    max_dimension: int | None = None,
) -> dict:
    """
    Save img as a JPEG at out_path, at or under target_mb when it is set
    (see encode_to_target).

    Returns {"size_mb", "width", "height", "quality", "hit_target"} describing
    the result actually written. "hit_target" is False only in the genuine
    edge case where even quality 20 at a 100px-longest-edge floor still
    exceeds target_mb (an unreasonably small target for the image) -- the
    caller can use it to warn the user instead of silently handing back an
    over-target file with no explanation.
    """
    target_bytes = target_mb * 1024 * 1024 if target_mb else None
    data, made = encode_to_target(img, target_bytes, max_dimension)
    with open(out_path, "wb") as f:
        f.write(data)
    return dict(made, size_mb=len(data) / 1024 / 1024,
                hit_target=target_bytes is None or len(data) <= target_bytes)


def reduce_together(paths: list[str], total_mb: float, reduce_one) -> list:
    """All photos together under total_mb ("these 12 photos, 5 MB in
    all"). The size is shared by need, not equally: the photos go from
    the smallest file to the largest, each gets an equal share of what is
    still free, and a photo already under its share is copied as it is,
    so what it does not use goes to the larger ones after it. The same
    for a photo that comes out under its share.

    reduce_one(path, share_mb) makes one photo (reduce_photo) and returns
    its result; an error is kept for that photo and its share stays free.
    Returns [(path, result or exception)] in the order of paths."""
    free = total_mb * 1024 * 1024
    order = sorted(paths, key=lambda p: (os.path.getsize(p) if os.path.isfile(p) else 0))
    done = {}
    for k, path in enumerate(order):
        share = free / (len(order) - k)
        try:
            result = reduce_one(path, share / 1024 / 1024)
        except Exception as e:
            done[path] = e
            continue
        free -= result["size_mb"] * 1024 * 1024
        done[path] = result
    return [(path, done[path]) for path in paths]


# What reduce_photo did, for the status line.
COPIED = "copied"   # the photo was already under the size: a plain copy
KEPT = "kept"       # it could not be made smaller: a plain copy


def reduce_photo(input_path: str, img: Image.Image, reserve, target_mb: float, changed: bool = False,
                 max_dimension: int | None = None) -> dict:
    """
    Makes the photo file input_path smaller, to target_mb or under. The
    result is never bigger than the input file.

    img is the opened photo (load_image), with the crop when one was
    made; `changed` says that img is no longer the whole picture of the
    file. reserve(suffix) gives the path to write to (a new, free name:
    the input is never written to).

      - Already under the size and nothing else asked: a copy of the
        file, in its own format ("how": COPIED).
      - Every result is without the GPS position and keeps the date the
        photo was taken (see copy_without_position, date_only_exif).
      - Otherwise a JPEG under the size. If that JPEG is not smaller than
        the input, the input's own bytes are kept ("how": KEPT).
      - A cropped or pixel-resized photo cannot be a copy. Its result is
        held under the input's size as well; a PNG stays a PNG when that
        is small enough.

    Returns {"path", "size_mb", "width", "height", "hit_target", "how",
    "white_background"}; white_background is True when clear parts of
    the original are white in the result.
    """
    target_bytes = target_mb * 1024 * 1024
    in_bytes = os.path.getsize(input_path)
    own_suffix = Path(input_path).suffix
    if max_dimension and max(img.size) > max_dimension:
        img = resize_max_dimension(img, max_dimension)
        changed = True

    def done(path, size, width, height, how=""):
        return {"path": path, "size_mb": size / 1024 / 1024, "width": width, "height": height,
                "hit_target": size <= target_bytes, "how": how,
                "white_background": not how and has_see_through(input_path)}

    def copy(how):
        path = reserve(own_suffix)
        size = copy_without_position(input_path, path)
        return done(path, size, img.width, img.height, how)

    def write(data, suffix, width, height):
        path = reserve(suffix)
        with open(path, "wb") as f:
            f.write(data)
        return done(path, len(data), width, height)

    exif = date_only_exif(input_path)
    if not changed:
        if in_bytes <= target_bytes:
            return copy(COPIED)
        data, made = encode_to_target(img, target_bytes, exif=exif)
        if len(data) >= in_bytes:
            return copy(KEPT)
        return write(data, ".jpg", made["width"], made["height"])

    ceiling = min(target_bytes, in_bytes)
    if own_suffix.lower() == ".png":
        png = _encode_png(img, exif)
        if len(png) <= ceiling:
            return write(png, ".png", img.width, img.height)
    data, made = encode_to_target(img, ceiling, exif=exif)
    return write(data, ".jpg", made["width"], made["height"])
