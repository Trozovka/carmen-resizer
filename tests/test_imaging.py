import os

import pytest

from app.imaging import (
    CropBox,
    UnsupportedImageError,
    crop_image,
    load_image,
    resize_max_dimension,
    save_to_target_mb,
)


def test_load_image(sample_image_path):
    img = load_image(sample_image_path)
    assert img.size == (1600, 1200)


def test_load_invalid_image_raises_clear_error(invalid_image_path):
    with pytest.raises(UnsupportedImageError):
        load_image(invalid_image_path)


def test_crop_image_pixel_coords(sample_image_path):
    img = load_image(sample_image_path)
    box = CropBox(left=100, top=50, right=500, bottom=350)
    cropped = crop_image(img, box)
    assert cropped.size == (400, 300)


def test_crop_clamps_out_of_bounds_box(sample_image_path):
    img = load_image(sample_image_path)
    box = CropBox(left=-50, top=-50, right=99999, bottom=99999)
    cropped = crop_image(img, box)
    assert cropped.size == img.size


def test_crop_handles_reversed_coordinates(sample_image_path):
    """User can drag a crop rectangle in any direction."""
    img = load_image(sample_image_path)
    box = CropBox(left=500, top=350, right=100, bottom=50)  # bottom-right to top-left drag
    cropped = crop_image(img, box)
    assert cropped.size == (400, 300)


def test_resize_max_dimension_downscales(sample_image_path):
    img = load_image(sample_image_path)
    resized = resize_max_dimension(img, 800)
    assert max(resized.size) == 800
    assert resized.size[0] / resized.size[1] == pytest.approx(img.size[0] / img.size[1], rel=0.02)


def test_resize_max_dimension_does_not_upscale(sample_image_path):
    img = load_image(sample_image_path)
    resized = resize_max_dimension(img, 5000)
    assert resized.size == img.size


def test_save_to_target_mb_hits_target(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    out = str(tmp_path / "out.jpg")
    target_mb = 0.1  # 100KB, expressed in MB like the UI field now is
    result = save_to_target_mb(img, out, target_mb=target_mb)

    actual_mb = os.path.getsize(out) / 1024 / 1024
    assert actual_mb <= target_mb * 1.05  # small tolerance for JPEG step granularity
    assert result["size_mb"] == pytest.approx(actual_mb, rel=0.01)
    assert result["width"] > 0 and result["height"] > 0


def test_save_to_target_mb_very_small_target_shrinks_dimensions(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    out = str(tmp_path / "tiny.jpg")
    result = save_to_target_mb(img, out, target_mb=0.005)  # 5KB

    actual_mb = os.path.getsize(out) / 1024 / 1024
    # Should get close to the target by shrinking dimensions, since quality
    # alone at 1600x1200 can't reach 5KB.
    assert actual_mb < 0.02
    assert result["width"] < img.width


def test_save_with_max_dimension_only_no_target_mb(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    out = str(tmp_path / "resized_only.jpg")
    result = save_to_target_mb(img, out, target_mb=None, max_dimension=400)
    assert result["width"] <= 400 and result["height"] <= 400
    assert os.path.exists(out)


def test_crop_then_target_mb_pipeline(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    cropped = crop_image(img, CropBox(0, 0, 800, 600))
    out = str(tmp_path / "cropped_target.jpg")
    result = save_to_target_mb(cropped, out, target_mb=0.05)  # 50KB
    assert os.path.getsize(out) / 1024 / 1024 <= 0.05 * 1.05
    assert result["width"] <= 800


def test_hit_target_true_for_reachable_target(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    out = str(tmp_path / "reachable.jpg")
    result = save_to_target_mb(img, out, target_mb=0.1)
    assert result["hit_target"] is True


def test_hit_target_false_for_unreachably_small_target(sample_image_path, tmp_path):
    # Even the 100px-longest-edge floor at quality 20 can't get down to a
    # handful of bytes -- hit_target should say so instead of silently
    # handing back an over-target file with no explanation.
    img = load_image(sample_image_path)
    out = str(tmp_path / "unreachable.jpg")
    result = save_to_target_mb(img, out, target_mb=0.0001)  # ~100 bytes
    assert result["hit_target"] is False
    assert result["size_mb"] > 0.0001


def test_hit_target_true_when_no_target_specified(sample_image_path, tmp_path):
    img = load_image(sample_image_path)
    out = str(tmp_path / "no_target.jpg")
    result = save_to_target_mb(img, out, target_mb=None)
    assert result["hit_target"] is True


def test_see_through_png_gets_a_white_background(tmp_path):
    from PIL import Image
    from app.imaging import load_image
    img = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    img.paste((0, 150, 136, 255), (10, 10, 30, 30))
    path = tmp_path / "logo.png"
    img.save(path)
    loaded = load_image(str(path))
    assert loaded.mode == "RGB"
    assert loaded.getpixel((2, 2)) == (255, 255, 255)
    assert loaded.getpixel((20, 20)) == (0, 150, 136)
