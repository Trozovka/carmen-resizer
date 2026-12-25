"""
A photo or video sent ashore must not carry the place where it was
taken (the ship's position). The new file keeps the date it was taken
or filmed, and the picture stays the right way up. The original is
never touched.

These tests read the metadata of the OUTPUT file: the GPS part of the
EXIF for photos, the container tags (location,
com.apple.quicktime.location.ISO6709) through ffprobe for videos.
"""
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from app import video as video_mod

POSITION = "+12.3456+123.4567/"
FILMED_UTC = "2025-03-04T05:06:07"


def _tags(ffprobe_bin, path) -> dict:
    out = subprocess.run([ffprobe_bin, "-v", "error", "-show_entries", "format_tags:stream_tags",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=30, check=True)
    data = json.loads(out.stdout)
    tags = dict(data.get("format", {}).get("tags", {}))
    for stream in data.get("streams", []):
        for k, v in (stream.get("tags") or {}).items():
            tags[f"stream:{k}"] = v
    return tags


def _assert_no_position(tags: dict):
    for key, value in tags.items():
        assert "location" not in key.lower(), (key, value)
        assert "123.4567" not in str(value), (key, value)


def _assert_filming_date(tags: dict):
    assert tags.get("creation_time", "").startswith(FILMED_UTC), tags


def _make_video_with_position(ffmpeg_bin, out: Path, apple: bool = False, duration: int = 3):
    cmd = [ffmpeg_bin, "-y", "-v", "error",
           "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=320x240:rate=15",
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]
    if apple:
        # As an iPhone writes it: QuickTime keys, the date with its own time zone.
        cmd += ["-movflags", "use_metadata_tags",
                "-metadata", "com.apple.quicktime.location.ISO6709=+12.3456+123.4567+010.000/",
                "-metadata", "com.apple.quicktime.creationdate=2025-03-04T13:06:07+0800",
                "-metadata", f"location={POSITION}"]
    else:
        cmd += ["-metadata", f"location={POSITION}",
                "-metadata", f"creation_time={FILMED_UTC}.000000Z"]
    cmd += [str(out)]
    subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True)
    return out


@pytest.mark.parametrize("name,apple", [("clip.mp4", False), ("phone.mov", True)])
def test_resized_video_has_no_position_and_keeps_the_filming_date(ffmpeg_bin, ffprobe_bin, tmp_path, name, apple):
    src = _make_video_with_position(ffmpeg_bin, tmp_path / name, apple=apple)
    before = src.read_bytes()
    assert any("location" in k for k in _tags(ffprobe_bin, src))  # the fixture really has a position

    info = video_mod.probe(ffprobe_bin, str(src))
    assert info.creation_time and info.creation_time.startswith(FILMED_UTC)
    plan = video_mod.plan_fit(1.0, info.duration, info.has_audio, info.display_width, info.display_height,
                              info.fps)
    out = tmp_path / "out.mp4"
    video_mod.fit_video(ffmpeg_bin, str(src), str(out), plan, 1.0, info.duration,
                        creation_time=info.creation_time)
    tags = _tags(ffprobe_bin, out)
    _assert_no_position(tags)
    _assert_filming_date(tags)
    assert src.read_bytes() == before  # the original is never touched


def test_filming_time_reads_the_usual_tags():
    assert video_mod.filming_time({"creation_time": "2025-03-04T05:06:07.000000Z"}) == \
        "2025-03-04T05:06:07.000000Z"
    assert video_mod.filming_time({"com.apple.quicktime.creationdate": "2025-03-04T13:06:07+0800"}) == \
        "2025-03-04T05:06:07.000000Z"
    assert video_mod.filming_time({"creation_time": "not a date"}) is None
    assert video_mod.filming_time({}) is None
    assert video_mod.filming_time(None) is None


# --- through the real tabs -------------------------------------------------

@pytest.fixture(scope="module")
def tk_root():
    pytest.importorskip("tkinterdnd2")
    from tkinterdnd2 import TkinterDnD
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    yield root
    root.destroy()


def test_every_split_part_has_no_position_and_keeps_the_date(tk_root, tmp_path, ffmpeg_bin, ffprobe_bin,
                                                             background_inline):
    from app.gui.split_tab import SplitVideoTab

    src = _make_video_with_position(ffmpeg_bin, tmp_path / "clip.mp4", duration=4)
    tab = SplitVideoTab(tk_root)
    tab._load_video(str(src))
    tab.mode_var.set("parts")
    tab.num_parts_var.set("2")
    tab._on_split()
    parts = sorted((tmp_path / "split video").iterdir())
    assert len(parts) == 2
    for part in parts:
        tags = _tags(ffprobe_bin, part)
        _assert_no_position(tags)
        _assert_filming_date(tags)
    tab.destroy()


def test_reduce_tab_one_video_and_many_have_no_position(tk_root, tmp_path, ffmpeg_bin, ffprobe_bin,
                                                         background_inline):
    from app.gui.reduce_tab import ReduceVideoTab

    one = _make_video_with_position(ffmpeg_bin, tmp_path / "one.mp4")
    tab = ReduceVideoTab(tk_root)
    tab._load_selection([str(one)])
    with patch("app.gui.reduce_tab.messagebox.showwarning"):
        tab._encode_single(1.0)
    tags = _tags(ffprobe_bin, tmp_path / "resized video" / "one.mp4")
    _assert_no_position(tags)
    _assert_filming_date(tags)

    many = [_make_video_with_position(ffmpeg_bin, tmp_path / f"m{i}.mp4") for i in (1, 2)]
    tab._bulk_worker([str(p) for p in many], target_mb=1.0)
    for p in many:
        tags = _tags(ffprobe_bin, tmp_path / "resized video" / p.name)
        _assert_no_position(tags)
        _assert_filming_date(tags)
    tab.destroy()


# --- photos ------------------------------------------------------------------

from PIL import Image  # noqa: E402

from app import imaging  # noqa: E402

TAKEN = "2020:05:06 07:08:09"


def _photo_with_position(path: Path, size=(640, 480), fmt="JPEG", orientation=6, xmp=False) -> Path:
    """A made-up photo as a phone writes it: GPS position, date taken, a
    turn mark (6 = turn 90 degrees to show it)."""
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(0, size[1], 2):
        for x in range(0, size[0], 2):
            px[x, y] = ((x * 7) % 256, (y * 5) % 256, (x + y) % 256)
    exif = Image.Exif()
    exif[0x010F] = "TESTCAM"
    exif[0x0132] = TAKEN
    exif[0x0112] = orientation
    exif.get_ifd(0x8769).update({0x9003: TAKEN, 0x9004: TAKEN})
    exif.get_ifd(0x8825).update({1: "N", 2: (14.0, 35.0, 12.0), 3: "E", 4: (120.0, 58.0, 30.0)})
    extra = {}
    if xmp:
        extra["xmp"] = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description '
                        b'exif:GPSLatitude="14,35.2N" exif:GPSLongitude="120,58.5E"/></rdf:RDF></x:xmpmeta>')
    img.save(path, format=fmt, exif=exif.tobytes(), **({"quality": 95} if fmt == "JPEG" else {}), **extra)
    return path


def _assert_photo_has_no_position(path):
    data = Path(path).read_bytes()
    with Image.open(path) as img:
        exif = img.getexif()
        assert 0x8825 not in exif
        assert not exif.get_ifd(0x8825)
    assert b"GPSLatitude" not in data


def _assert_photo_keeps_date(path):
    with Image.open(path) as img:
        exif = img.getexif()
        assert exif.get_ifd(0x8769).get(0x9003) == TAKEN
        assert exif.get(0x0132) == TAKEN


def _reserve_in(folder: Path):
    def reserve(suffix):
        return folder / f"out{suffix}"
    return reserve


def _scan_data(data: bytes) -> bytes:
    return data[data.index(b"\xff\xda"):]


def test_photo_copied_as_it_is_has_no_position_keeps_date_and_picture(tmp_path):
    """HQ's small.jpg case: a photo already under the size."""
    src = _photo_with_position(tmp_path / "small.jpg", xmp=True)
    before = src.read_bytes()
    assert Image.open(src).getexif().get_ifd(0x8825)  # the fixture really has a position
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    result = imaging.reduce_photo(str(src), imaging.load_image(str(src)), _reserve_in(out_dir), 5.0)
    assert result["how"] == imaging.COPIED
    out = Path(result["path"])
    _assert_photo_has_no_position(out)
    _assert_photo_keeps_date(out)
    with Image.open(out) as img:
        assert img.getexif().get(0x0112) == 6   # the turn mark stays: still the right way up
        assert img.getexif().get(0x010F) == "TESTCAM"
    # Not stored again: the picture data is the same bytes.
    assert _scan_data(out.read_bytes()) == _scan_data(before)
    assert result["size_mb"] * 1024 * 1024 == out.stat().st_size
    assert src.read_bytes() == before  # the original is never touched


def test_resized_photo_has_no_position_keeps_date_and_is_upright(tmp_path):
    src = _photo_with_position(tmp_path / "big.jpg", size=(1600, 1200))
    before = src.read_bytes()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    result = imaging.reduce_photo(str(src), imaging.load_image(str(src)), _reserve_in(out_dir), 0.05)
    assert result["how"] == ""
    out = Path(result["path"])
    _assert_photo_has_no_position(out)
    _assert_photo_keeps_date(out)
    with Image.open(out) as img:
        assert img.getexif().get(0x0112) in (None, 1)  # already turned: no turn mark
        assert img.height > img.width                  # turned by the mark 6 of the original
    assert src.read_bytes() == before


def test_cropped_png_and_copied_png_have_no_position(tmp_path):
    src = _photo_with_position(tmp_path / "shot.png", size=(300, 200), fmt="PNG", orientation=1)
    assert Image.open(src).getexif().get_ifd(0x8825)
    for n, changed in enumerate((False, True)):
        out_dir = tmp_path / f"out{n}"
        out_dir.mkdir()
        img = imaging.load_image(str(src))
        if changed:
            img = img.crop((0, 0, 200, 150))
        result = imaging.reduce_photo(str(src), img, _reserve_in(out_dir), 5.0, changed=changed)
        _assert_photo_has_no_position(result["path"])
        _assert_photo_keeps_date(result["path"])


def test_photo_with_unreadable_exif_loses_the_whole_exif_not_the_picture(tmp_path):
    src = _photo_with_position(tmp_path / "odd.jpg")
    data = bytearray(src.read_bytes())
    at = data.index(b"Exif\x00\x00") + 6
    data[at:at + 2] = b"XX"  # the EXIF block can no longer be read
    src.write_bytes(bytes(data))
    out = tmp_path / "copy.jpg"
    imaging.copy_without_position(str(src), out)
    assert b"Exif\x00\x00" not in out.read_bytes()
    assert _scan_data(out.read_bytes()) == _scan_data(bytes(data))


def test_second_look_no_copied_photo_leaves_with_a_position(tmp_path):
    """Whatever the first cut misses, the copy is read again with the picture
    library: a JPG then loses all its details, another kind of file is refused."""
    from app import imaging
    src = _photo_with_position(tmp_path / "gps.jpg")
    # the first cut switched off: the second look must still catch it
    with patch.object(imaging, "_jpeg_without_gps", lambda data: data):
        out = tmp_path / "out.jpg"
        imaging.copy_without_position(str(src), str(out))
    _assert_photo_has_no_position(out)
    assert _scan_data(out.read_bytes()) == _scan_data(src.read_bytes())  # the picture itself untouched
    # another kind of file with a position is refused, never copied as it is
    webp = _photo_with_position(tmp_path / "gps.webp", fmt="WEBP")
    with pytest.raises(imaging.UnsupportedImageError, match="GPS position"):
        imaging.copy_without_position(str(webp), str(tmp_path / "out.webp"))
    assert not (tmp_path / "out.webp").exists()
