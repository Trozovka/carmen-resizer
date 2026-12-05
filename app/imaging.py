"""
Photo crop/resize/target-size logic. No GUI code here so it can be
unit-tested directly against generated sample images.
"""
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


def load_image(path: str) -> Image.Image:
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)  # respect camera-rotation EXIF tag
        img.load()
    except Exception as e:
        raise UnsupportedImageError(f"Could not open '{Path(path).name}' as an image.") from e

    if img.mode not in ("RGB", "L"):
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


def save_to_target_mb(
    img: Image.Image,
    out_path: str,
    target_mb: float | None = None,
    max_dimension: int | None = None,
) -> dict:
    """
    Save img as a JPEG at out_path. If target_mb is set, iteratively lowers
    JPEG quality (90 down to 20), then shrinks dimensions by 15% at a time
    and retries the quality sweep, until the file is at or under target_mb
    (or dimensions bottom out at 100px, whichever comes first).

    Returns {"size_mb", "width", "height", "quality", "hit_target"} describing
    the result actually written. "hit_target" is False only in the genuine
    edge case where even quality 20 at a 100px-longest-edge floor still
    exceeds target_mb (an unreasonably small target for the image) -- the
    caller can use it to warn the user instead of silently handing back an
    over-target file with no explanation.
    """
    current = resize_max_dimension(img, max_dimension) if max_dimension else img

    if not target_mb:
        data = _encode_jpeg(current, quality=90)
        with open(out_path, "wb") as f:
            f.write(data)
        return {
            "size_mb": len(data) / 1024 / 1024, "width": current.width, "height": current.height, "quality": 90,
            "hit_target": True,
        }

    target_bytes = target_mb * 1024 * 1024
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

    with open(out_path, "wb") as f:
        f.write(best_data)

    return {
        "size_mb": len(best_data) / 1024 / 1024, "width": best_w, "height": best_h, "quality": best_q,
        "hit_target": len(best_data) <= target_bytes,
    }
