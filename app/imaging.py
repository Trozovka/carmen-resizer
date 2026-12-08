"""
Photo crop/resize/target-size logic. No GUI code here so it can be
unit-tested directly against generated sample images.
"""
import os
import shutil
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


def _encode_jpeg(img: Image.Image, quality: int) -> bytes:
    buf = BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def _encode_png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def encode_to_target(img: Image.Image, target_bytes: float | None = None,
                     max_dimension: int | None = None) -> tuple[bytes, dict]:
    """
    img as JPEG bytes. If target_bytes is set, iteratively lowers JPEG
    quality (90 down to 20), then shrinks dimensions by 15% at a time and
    retries the quality sweep, until the data is at or under target_bytes
    (or dimensions bottom out at 100px, whichever comes first).

    Returns (data, {"width", "height", "quality"}) of the best found.
    """
    current = resize_max_dimension(img, max_dimension) if max_dimension else img

    if not target_bytes:
        return _encode_jpeg(current, quality=90), {"width": current.width, "height": current.height, "quality": 90}

    quality_steps = list(range(90, 19, -5))  # 90, 85, ..., 20
    best_data, best_w, best_h, best_q = None, current.width, current.height, quality_steps[-1]

    while True:
        for q in quality_steps:
            data = _encode_jpeg(current, quality=q)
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

      - Already under the size and nothing else asked: a plain copy of
        the file, in its own format ("how": COPIED).
      - Otherwise a JPEG under the size. If that JPEG is not smaller than
        the input, the input's own bytes are kept ("how": KEPT).
      - A cropped or pixel-resized photo cannot be a copy. Its result is
        held under the input's size as well; a PNG stays a PNG when that
        is small enough.

    Returns {"path", "size_mb", "width", "height", "hit_target", "how"}.
    """
    target_bytes = target_mb * 1024 * 1024
    in_bytes = os.path.getsize(input_path)
    own_suffix = Path(input_path).suffix
    if max_dimension and max(img.size) > max_dimension:
        img = resize_max_dimension(img, max_dimension)
        changed = True

    def done(path, size, width, height, how=""):
        return {"path": path, "size_mb": size / 1024 / 1024, "width": width, "height": height,
                "hit_target": size <= target_bytes, "how": how}

    def copy(how):
        path = reserve(own_suffix)
        shutil.copyfile(input_path, path)
        return done(path, in_bytes, img.width, img.height, how)

    def write(data, suffix, width, height):
        path = reserve(suffix)
        with open(path, "wb") as f:
            f.write(data)
        return done(path, len(data), width, height)

    if not changed:
        if in_bytes <= target_bytes:
            return copy(COPIED)
        data, made = encode_to_target(img, target_bytes)
        if len(data) >= in_bytes:
            return copy(KEPT)
        return write(data, ".jpg", made["width"], made["height"])

    ceiling = min(target_bytes, in_bytes)
    if own_suffix.lower() == ".png":
        png = _encode_png(img)
        if len(png) <= ceiling:
            return write(png, ".png", img.width, img.height)
    data, made = encode_to_target(img, ceiling)
    return write(data, ".jpg", made["width"], made["height"])
