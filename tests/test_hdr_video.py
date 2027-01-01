"""HDR video (HLG of an iPhone, PQ / HDR10 of other phones) becomes a
normal video: normal brightness, normal colours, the right marks in the
file. A normal video gets exactly the commands it always had.

The clip is made here with known values, so the result is measured:
four bands, left to right: 18 % grey (26 nits), white paper (203 nits),
the brightest light (1000 nits), and a red inside normal colours."""
import json
import subprocess

import pytest

from app import video as v
from app import video_player

W, H = 320, 180
# BT.2100 signal of each band: (HLG, PQ), for R, G, B alike
GREYS = [(0.378, 0.377), (0.75, 0.581), (1.0, 0.752)]
# BT.709 red (1, 0, 0) at 203 nits, in BT.2020 light: 0.6274, 0.0691, 0.0164. HLG signal:
RED_HLG = (0.672, 0.247, 0.127)
RED_PQ = (0.535, 0.321, 0.198)


def _yuv10(rgb):
    r, g, b = rgb
    y = 0.2627 * r + 0.6780 * g + 0.0593 * b
    return (round(64 + 876 * y), round(512 + 896 * (b - y) / 1.8814), round(512 + 896 * (r - y) / 1.4746))


def _raw_frame(pq: bool) -> bytes:
    bands = [_yuv10((pair[pq],) * 3) for pair in GREYS] + [_yuv10(RED_PQ if pq else RED_HLG)]

    def plane(i, w, h):
        row = b"".join(bands[x * 4 // w][i].to_bytes(2, "little") for x in range(w))
        return row * h
    return plane(0, W, H) + plane(1, W // 2, H // 2) + plane(2, W // 2, H // 2)


def _hdr_clip(ffmpeg, path, transfer="arib-std-b67", primaries="bt2020", matrix="bt2020nc", extra=()):
    marks = ["-color_primaries", primaries, "-color_trc", transfer, "-colorspace", matrix, "-color_range", "tv"]
    x265 = f"log-level=error:colorprim={primaries}:transfer={transfer}:colormatrix={matrix}:range=limited"
    r = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", f"{W}x{H}", "-r", "30", *marks,
         "-i", "-", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", *marks, "-c:v", "libx265", "-preset", "ultrafast",
         "-crf", "8", "-pix_fmt", "yuv420p10le", "-x265-params", ":".join([x265, *extra]), "-tag:v", "hvc1",
         "-c:a", "aac", "-shortest", str(path)],
        input=_raw_frame(transfer == "smpte2084") * 60, capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-600:]
    return str(path)


def _bands(ffmpeg, path):
    """The stored values (Y', 8 bit) in the middle of each band, and R, G, B of the red one as shown."""
    def raw(pix, extra=()):
        out = subprocess.run([ffmpeg, "-v", "error", "-ss", "1", "-i", path, "-frames:v", "1", *extra,
                              "-f", "rawvideo", "-pix_fmt", pix, "-"], capture_output=True).stdout
        return out
    luma = raw("yuv420p")
    ys = [luma[W * (H // 2) + W * (2 * i + 1) // 8] for i in range(4)]
    at = (W * (H // 2) + W * 7 // 8) * 3
    rgb = raw("rgb24", ("-vf", "scale=in_color_matrix=bt709"))
    return ys, tuple(rgb[at:at + 3])


def _stream(ffprobe, path):
    out = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-select_streams", "v", path],
                         capture_output=True, text=True).stdout
    return json.loads(out)["streams"][0]


def _is_normal(ffmpeg, ffprobe, path):
    s = _stream(ffprobe, path)
    assert (s["color_transfer"], s["color_primaries"], s["color_space"], s["color_range"], s["pix_fmt"]) == \
        ("bt709", "bt709", "bt709", "tv", "yuv420p")
    assert not s.get("side_data_list"), s.get("side_data_list")   # no HDR marks left behind
    (grey, white, bright, _red), (r, g, b) = _bands(ffmpeg, path)
    # Normal video: 18 % grey about 41 to 46 % of the signal, white paper 80 to 92 %, the brightest light at the top.
    assert 16 + 219 * 0.39 <= grey <= 16 + 219 * 0.47, grey
    assert 16 + 219 * 0.80 <= white <= 16 + 219 * 0.92, white
    assert white + 15 <= bright <= 236 and bright >= 228, bright
    assert r >= 190 and g <= 40 and b <= 40, (r, g, b)            # red stays red


@pytest.mark.parametrize("transfer", ["arib-std-b67", "smpte2084"])
def test_hdr_becomes_a_normal_video_under_the_size(ffmpeg_bin, ffprobe_bin, tmp_path, transfer):
    clip = _hdr_clip(ffmpeg_bin, tmp_path / "phone.mov", transfer)
    info = v.probe(ffprobe_bin, clip)
    assert info.hdr is not None and info.hdr.transfer == transfer
    hdr = v.hdr_to_convert(ffmpeg_bin, info)
    assert hdr == info.hdr
    plan = v.plan_fit(0.2, info.duration, info.has_audio, W, H, info.fps)
    out = str(tmp_path / "fit.mp4")
    done = v.fit_video(ffmpeg_bin, clip, out, plan, 0.2, info.duration, hdr=hdr)
    assert done["under"] and v.probe(ffprobe_bin, out).hdr is None
    _is_normal(ffmpeg_bin, ffprobe_bin, out)
    part = str(tmp_path / "part.mp4")
    v.run_ffmpeg_with_progress(
        v.build_split_segment_command(ffmpeg_bin, clip, part, 0.0, 1.5, 800, 96, True, hdr=hdr), 1.5)
    _is_normal(ffmpeg_bin, ffprobe_bin, part)


def test_the_preview_and_play_show_the_colours_of_the_new_file(ffmpeg_bin, ffprobe_bin, tmp_path):
    from PIL import Image
    clip = _hdr_clip(ffmpeg_bin, tmp_path / "phone.mov")
    hdr = v.hdr_to_convert(ffmpeg_bin, v.probe(ffprobe_bin, clip))
    still = tmp_path / "still.png"
    v.extract_frame_at(ffmpeg_bin, clip, str(still), 1.0, hdr)
    player = video_player.VideoPlayer(clip, hdr=hdr)
    assert player.open()
    frames = [Image.open(still).convert("RGB"), player.seek_and_grab(1.0)]
    player.release()
    for frame in frames:
        assert frame.size == (W, H)
        grey, white, bright, red = (frame.getpixel((W * (2 * i + 1) // 8, H // 2)) for i in range(4))
        assert 97 <= grey[1] <= 121 and 203 <= white[1] <= 236 and bright[1] >= 246, (grey, white, bright)
        assert red[0] >= 190 and max(red[1:]) <= 40, red


def test_hdr_that_is_not_certain_is_left_as_it_was():
    sure = {"color_transfer": "arib-std-b67", "color_primaries": "bt2020", "color_space": "bt2020nc"}
    dovi = lambda n: [{"side_data_type": "DOVI configuration record", "dv_profile": 8, "dv_bl_signal_compatibility_id": n}]
    assert v.read_hdr(sure).transfer == "arib-std-b67" and v.read_hdr(sure).peak_nits == 1000
    assert v.read_hdr(dict(sure, side_data_list=dovi(4))) == v.read_hdr(sure)      # iPhone: Dolby Vision 8.4, HLG base
    assert v.read_hdr(dict(sure, side_data_list=dovi(0))) is None                  # no base that can be shown
    assert v.read_hdr(dict(sure, color_transfer="smpte2084", side_data_list=dovi(4))) is None
    for key in sure:
        assert v.read_hdr({k: x for k, x in sure.items() if k != key}) is None     # a mark is missing
    assert v.read_hdr(dict(sure, color_transfer="bt709")) is None
    assert v.read_hdr(dict(sure, color_transfer="bt2020-10")) is None              # wide colours, not HDR
    light = [{"side_data_type": "Content light level metadata", "max_content": 600, "max_average": 200}]
    master = [{"side_data_type": "Mastering display metadata", "max_luminance": "40000000/10000"}]
    pq = dict(sure, color_transfer="smpte2084")
    assert v.read_hdr(pq).peak_nits == 1000
    assert v.read_hdr(dict(pq, side_data_list=light)).peak_nits == 600
    assert v.read_hdr(dict(pq, side_data_list=master)).peak_nits == 4000
    assert v.read_hdr(dict(pq, side_data_list=[dict(light[0], max_content=0)])).peak_nits == 1000


def test_without_the_needed_filters_the_video_is_made_as_before(tmp_path, ffmpeg_bin):
    """The Linux program uses the ffmpeg of the system, which may be built without them."""
    info = v.VideoInfo(1, W, H, W, H, 0, False, hdr=v.Hdr("arib-std-b67", "bt2020nc", 1000))
    assert v.hdr_to_convert(ffmpeg_bin, info) == info.hdr
    assert v.hdr_to_convert(str(tmp_path / "no-such-ffmpeg"), info) is None


def test_a_normal_video_gets_the_same_commands_as_before(ffprobe_bin, ffmpeg_bin, sample_video_short_path):
    info = v.probe(ffprobe_bin, sample_video_short_path)
    assert info.hdr is None and v.hdr_to_convert("never started", info) is None
    plan = v.plan_fit(3, 10, True, 1920, 1080, 30)
    _first, second = v.build_fit_commands("ffmpeg", "in.mp4", "out.mp4", plan, "log", hdr=None)
    assert second == ["ffmpeg", "-y", "-i", "in.mp4", "-vf", f"scale={plan['width']}:{plan['height']}:flags=lanczos",
                      "-c:v", "libx264", "-preset", "medium", "-b:v", f"{plan['video_kbps']}k", "-pix_fmt", "yuv420p",
                      "-passlogfile:v", "log", "-pass:v", "2", "-c:a", "aac", "-b:a", f"{plan['audio_kbps']}k",
                      "-ac", str(plan["audio_channels"]), "-map_metadata", "-1", "-movflags", "+faststart", "out.mp4"]
    split = v.build_split_segment_command("ffmpeg", "in.mp4", "out.mp4", 0, 5, 800, 96, True)
    assert "-vf" not in split and "-color_trc" not in split
    assert video_player._frame_filter(None, None) is None
