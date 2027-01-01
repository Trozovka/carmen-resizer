import time

import pytest
from PIL import Image

from app.video_player import VideoPlayer


def test_open_and_seek_and_grab(ffmpeg_bin, sample_video_path):
    player = VideoPlayer(sample_video_path)
    assert player.open()
    frame = player.seek_and_grab(2.0)
    assert frame is not None
    assert isinstance(frame, Image.Image)
    player.release()


def test_open_invalid_file_returns_false(invalid_video_path):
    player = VideoPlayer(invalid_video_path)
    assert player.open() is False


def test_play_delivers_multiple_frames_at_roughly_source_framerate(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    assert player.open()

    frames = []
    player.play(on_frame=frames.append)
    time.sleep(1.5)
    count = len(frames)
    assert count > 5, f"expected several frames in 1.5s of playback, got {count}"

    player.pause()
    player.release()


def test_pause_actually_stops_frame_delivery(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    assert player.open()

    frames = []
    player.play(on_frame=frames.append)
    time.sleep(0.8)
    player.pause()
    count_at_pause = len(frames)

    time.sleep(0.5)
    count_after_wait = len(frames)

    assert count_after_wait == count_at_pause, (
        f"frames kept arriving after pause() returned: {count_at_pause} -> {count_after_wait}"
    )
    player.release()


def test_is_playing_reflects_state(sample_video_path):
    player = VideoPlayer(sample_video_path)
    player.open()
    assert player.is_playing is False

    player.play(on_frame=lambda img: None)
    time.sleep(0.1)
    assert player.is_playing is True

    player.pause()
    assert player.is_playing is False
    player.release()


def test_release_stops_playback_and_ends_ffmpeg(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    player.open()
    frames = []
    player.play(on_frame=frames.append)
    time.sleep(0.3)
    player.release()
    count_at_release = len(frames)
    time.sleep(0.4)
    assert len(frames) == count_at_release
    assert player._proc is None


def test_playback_naturally_finishes_and_calls_on_finished(ffmpeg_bin, tmp_path):
    import subprocess
    short = tmp_path / "very_short.mp4"
    subprocess.run([
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=10",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(short),
    ], check=True, capture_output=True)

    player = VideoPlayer(str(short))
    assert player.open()

    finished = []
    player.play(on_frame=lambda img: None, on_finished=lambda: finished.append(True))

    for _ in range(30):
        if finished:
            break
        time.sleep(0.1)

    assert finished, "on_finished was never called after the clip ended"
    assert player.is_playing is False
    player.release()


# --- pause and release never hold up the caller (the UI thread) --------------

def test_pause_and_release_do_not_wait_for_the_playback_thread(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    assert player.open()
    frames = []
    player.play(on_frame=frames.append)
    time.sleep(0.4)

    started = time.monotonic()
    player.pause()
    assert time.monotonic() - started < 0.2
    assert player.is_playing is False

    player.play(on_frame=frames.append)  # play again right away: no second reader on the same file
    time.sleep(0.3)
    started = time.monotonic()
    player.release()
    assert time.monotonic() - started < 0.2
    assert player._proc is None


def test_player_source_has_no_thread_join():
    import inspect
    from app import video_player
    assert ".join(" not in inspect.getsource(video_player)


def test_pause_does_not_call_on_finished(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    assert player.open()
    finished = []
    player.play(on_frame=lambda img: None, on_finished=lambda: finished.append(1))
    time.sleep(0.3)
    player.pause()
    time.sleep(0.3)
    assert finished == []  # only a video that ran to its end reports "finished"
    player.release()


def test_play_after_the_end_starts_again_from_the_beginning(ffmpeg_bin, tmp_path):
    import subprocess
    short = tmp_path / "very_short.mp4"
    subprocess.run([
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=10",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(short),
    ], check=True, capture_output=True)
    player = VideoPlayer(str(short))
    assert player.open()
    finished = []
    player.play(on_frame=lambda img: None, on_finished=lambda: finished.append(1))
    for _ in range(40):
        if finished:
            break
        time.sleep(0.1)
    assert finished

    frames = []
    player.play(on_frame=frames.append)  # second press of Play
    time.sleep(0.6)
    assert len(frames) >= 2, "Play after the end showed nothing"
    player.release()


# --- frames come from the app's own ffmpeg (no OpenCV, no NumPy) -------------

def _ffmpeg_frame(ffmpeg_bin, path, timestamp, tmp_path, extra=()):
    """The frame ffmpeg itself gives at a time, without loss (PNG)."""
    import subprocess
    out = tmp_path / "reference.png"
    subprocess.run([ffmpeg_bin, "-y", *extra, "-ss", f"{timestamp:.3f}", "-i", str(path), "-frames:v", "1",
                    "-pix_fmt", "rgb24", str(out)], check=True, capture_output=True)
    with Image.open(out) as img:
        return img.convert("RGB").copy()


def test_no_opencv_and_no_numpy_in_the_program():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for source in [root / "main.py", *sorted((root / "app").rglob("*.py"))]:
        text = source.read_text(encoding="utf-8")
        for line in text.splitlines():
            words = line.strip().split()
            if words[:1] in (["import"], ["from"]):
                assert words[1].split(".")[0] not in ("cv2", "numpy"), f"{source.name}: {line.strip()}"
    wanted = (root / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "opencv" not in wanted and "numpy" not in wanted


def test_grabbed_frame_is_the_very_picture_ffmpeg_gives(ffmpeg_bin, sample_video_path, tmp_path):
    player = VideoPlayer(sample_video_path)
    assert player.open()
    frame = player.seek_and_grab(2.0)
    player.release()
    reference = _ffmpeg_frame(ffmpeg_bin, sample_video_path, 2.0, tmp_path)
    assert frame.mode == "RGB"
    assert frame.size == reference.size == (1280, 720)
    assert frame.tobytes() == reference.tobytes()


def test_grab_after_the_end_gives_nothing(sample_video_path):
    player = VideoPlayer(sample_video_path)
    assert player.open()
    assert player.seek_and_grab(3600.0) is None
    player.release()


@pytest.mark.parametrize("turn, size", [("90", (720, 1280)), ("-90", (720, 1280)), ("180", (1280, 720))])
def test_phone_video_plays_the_same_way_up_as_the_still_preview(ffmpeg_bin, ffprobe_bin, sample_video_path,
                                                                tmp_path, turn, size):
    import subprocess
    from app import video as video_mod
    # A phone video: the frames are stored lying down, with a turn mark.
    phone = str(tmp_path / "phone.mp4")
    subprocess.run([ffmpeg_bin, "-y", "-display_rotation", turn, "-i", sample_video_path, "-c", "copy", phone],
                   check=True, capture_output=True)
    info = video_mod.probe(ffprobe_bin, phone)
    assert info.rotation == int(turn) % 360
    player = VideoPlayer(phone, fps=info.fps)
    assert player.open()
    grabbed = player.seek_and_grab(1.0)
    frames = []
    player.play(on_frame=frames.append)
    for _ in range(40):
        if frames:
            break
        time.sleep(0.1)
    player.release()
    # The still preview is ffmpeg's own frame, turned by ffmpeg. The crop
    # box is measured on it, so the played frames must be the same picture.
    still = tmp_path / "still.jpg"
    video_mod.extract_frame_at(ffmpeg_bin, phone, str(still), 1.0)
    with Image.open(still) as img:
        assert img.size == size
    assert grabbed.size == size == (info.display_width, info.display_height)
    assert frames and frames[0].size == size
    assert grabbed.tobytes() == _ffmpeg_frame(ffmpeg_bin, phone, 1.0, tmp_path).tobytes()
    # Play after the grab goes on with the very next frame, turned the same way.
    assert frames[0].tobytes() == _ffmpeg_frame(ffmpeg_bin, phone, 1.0 + 1 / info.fps, tmp_path).tobytes()


def test_ten_bit_video_gives_plain_rgb_frames(ffmpeg_bin, tmp_path):
    import subprocess
    deep = tmp_path / "ten_bit.mkv"
    subprocess.run([
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc2=duration=1:size=320x240:rate=10",
        "-c:v", "ffv1", "-pix_fmt", "yuv420p10le", str(deep),
    ], check=True, capture_output=True)
    player = VideoPlayer(str(deep))
    assert player.open()
    frame = player.seek_and_grab(0.5)
    frames = []
    player.play(on_frame=frames.append)
    for _ in range(40):
        if len(frames) >= 2:
            break
        time.sleep(0.1)
    player.release()
    assert frame is not None and frame.mode == "RGB" and frame.size == (320, 240)
    assert len(frames) >= 2 and frames[0].mode == "RGB" and frames[0].size == (320, 240)


def test_play_uses_the_frame_rate_of_the_video(sample_video_long_path, ffprobe_bin):
    from app import video as video_mod
    info = video_mod.probe(ffprobe_bin, sample_video_long_path)
    player = VideoPlayer(sample_video_long_path)
    assert player.open()
    assert abs(player._fps - info.fps) < 0.01
    given = VideoPlayer(sample_video_long_path, fps=12.5)  # the tab already knows it
    assert given.open()
    assert given._fps == 12.5


def test_play_after_pause_goes_on_where_it_stopped(ffmpeg_bin, tmp_path):
    import subprocess
    clip = tmp_path / "counting.mp4"
    subprocess.run([
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=8:size=320x240:rate=10",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", "1", "-pix_fmt", "yuv420p", str(clip),
    ], check=True, capture_output=True)
    player = VideoPlayer(str(clip))
    assert player.open()
    first_run = []
    player.play(on_frame=first_run.append)
    time.sleep(1.2)
    player.pause()
    shown = len(first_run)
    assert shown >= 5
    second_run = []
    player.play(on_frame=second_run.append)
    for _ in range(40):
        if second_run:
            break
        time.sleep(0.1)
    player.release()
    assert second_run, "Play after Pause showed nothing"
    # The next frame after the last one shown, not the first frame again.
    reference = _ffmpeg_frame(ffmpeg_bin, clip, shown / 10.0, tmp_path)
    assert second_run[0].tobytes() == reference.tobytes()
    assert second_run[0].tobytes() != first_run[0].tobytes()


def test_no_ffmpeg_is_left_running_after_pause_or_release(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    assert player.open()
    player.play(on_frame=lambda img: None)
    for _ in range(40):
        if player._proc is not None:
            break
        time.sleep(0.05)
    proc = player._proc
    assert proc is not None
    player.pause()
    proc.wait(timeout=5)  # ended by pause itself, at once
    player.play(on_frame=lambda img: None)
    for _ in range(40):
        if player._proc is not None:
            break
        time.sleep(0.05)
    second = player._proc
    assert second is not None and second is not proc
    player.release()
    second.wait(timeout=5)
    assert player._proc is None


def test_broken_frame_data_is_no_frame():
    import io
    from app.video_player import _read_frame
    assert _read_frame(io.BytesIO(b"")) is None
    assert _read_frame(io.BytesIO(b"P6\n2 2\n255\n" + bytes(5))) is None      # cut short
    assert _read_frame(io.BytesIO(b"P5\n2 2\n255\n" + bytes(12))) is None     # not the asked kind
    assert _read_frame(io.BytesIO(b"P6\nx y\n255\n" + bytes(12))) is None
    assert _read_frame(io.BytesIO(b"P6\n999999 999999\n255\n")) is None       # no absurd memory claim
    good = _read_frame(io.BytesIO(b"P6\n2 2\n255\n" + bytes(range(12))))
    assert good.size == (2, 2) and good.getpixel((1, 0)) == (3, 4, 5)


# --- ffmpeg cuts and reduces the played frames itself ------------------------

def _difference(a, b):
    """Mean difference of two pictures of the same size, 0 to 255."""
    from PIL import ImageChops
    assert a.size == b.size
    hist = ImageChops.difference(a, b).histogram()
    return sum((i % 256) * n for i, n in enumerate(hist)) / (a.size[0] * a.size[1] * 3)


def _first_played_frame(path, **play_options):
    player = VideoPlayer(path)
    assert player.open()
    frames = []
    player.play(on_frame=frames.append, **play_options)
    for _ in range(40):
        if frames:
            break
        time.sleep(0.1)
    player.release()
    assert frames, "Play showed nothing"
    return frames[0]


@pytest.mark.parametrize("turn", [None, "90"])
def test_played_frames_are_cut_and_reduced_like_the_app_did_it_before(ffmpeg_bin, sample_video_path, tmp_path,
                                                                     turn):
    import subprocess
    from app.gui.crop_canvas import make_preview
    from app.imaging import CropBox, crop_image
    path = sample_video_path
    if turn:
        path = str(tmp_path / "phone.mp4")
        subprocess.run([ffmpeg_bin, "-y", "-display_rotation", turn, "-i", sample_video_path, "-c", "copy", path],
                       check=True, capture_output=True)
    whole = _ffmpeg_frame(ffmpeg_bin, path, 0.0, tmp_path)  # the upright frame, as the still preview shows it

    # Reduced only (no crop box): the long side becomes 400.
    small = _first_played_frame(path, max_px=400)
    wanted = make_preview(whole, 400)
    assert small.size == wanted.size and max(small.size) == 400
    assert _difference(small, wanted) < 4

    # An odd crop box, not reduced: the very pixels of the box.
    box = (101, 57, 458, 412)
    cut = _first_played_frame(path, crop=box)
    assert cut.tobytes() == crop_image(whole, CropBox(*box)).tobytes()

    # Cut and reduced.
    both = _first_played_frame(path, crop=box, max_px=200)
    wanted = make_preview(crop_image(whole, CropBox(*box)), 200)
    assert both.size == wanted.size
    assert _difference(both, wanted) < 4

    # A frame smaller than the limit is never made larger.
    assert _first_played_frame(path, max_px=5000).size == whole.size


def test_reduced_size_is_the_rule_of_the_small_copies():
    from app.gui.crop_canvas import make_preview
    from app.video_player import reduced_size
    for size in [(3840, 2160), (2160, 3840), (1281, 719), (960, 960), (959, 3), (7, 5000)]:
        assert reduced_size(*size, 960) == make_preview(Image.new("RGB", size), 960).size
    assert reduced_size(3840, 2160, None) == (3840, 2160)


# --- the Play button of a video tab -------------------------------------------

@pytest.mark.usefixtures("background_inline")
def test_play_button_sends_the_cut_and_reduced_frame_with_its_real_size(ffmpeg_bin, tmp_path):
    import subprocess
    pytest.importorskip("tkinterdnd2")
    from tkinterdnd2 import TkinterDnD
    from app import video as video_mod
    from app.gui.reduce_tab import ReduceVideoTab
    from app.gui.video_tab_base import PLAY_FRAME_MAX_PX
    from app.imaging import CropBox
    try:
        root = TkinterDnD.Tk()
    except Exception as e:
        pytest.skip(f"No usable display for Tk/tkinterdnd2 in this environment: {e}")
    root.withdraw()
    big = tmp_path / "big.mp4"
    subprocess.run([ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=2560x1440:rate=10",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(big)],
                   check=True, capture_output=True)
    try:
        tab = ReduceVideoTab(root)
        tab.selected_paths = [str(big)]
        tab.info = video_mod.probe(tab.ffprobe, str(big))
        sent = []
        tab.ui.post_latest = lambda key, fn, player, img, real_size: sent.append((img.size, real_size))

        def play_until_a_frame():
            sent.clear()
            tab._on_toggle_play()
            assert tab.play_btn.cget("text") == "Pause"
            for _ in range(60):
                if sent:
                    break
                time.sleep(0.1)
            tab._on_toggle_play()  # Pause
            assert tab.play_btn.cget("text") == "Play"
            assert sent, "Play sent no frame to the screen"
            return sent[0]

        # Whole frame: a small picture for the screen, the real size beside it.
        shown, real = play_until_a_frame()
        assert real == (2560, 1440)
        assert shown == (PLAY_FRAME_MAX_PX, PLAY_FRAME_MAX_PX * 1440 // 2560)

        # With a crop box: the cut frame, the real size is the box.
        tab.crop_box_original = CropBox(200, 100, 2300, 1300)
        shown, real = play_until_a_frame()
        assert real == (2100, 1200)
        assert max(shown) == PLAY_FRAME_MAX_PX and abs(shown[0] / shown[1] - 2100 / 1200) < 0.01

        # A small crop box is shown as it is, not made larger.
        tab.crop_box_original = CropBox(10, 20, 331, 261)
        shown, real = play_until_a_frame()
        assert real == shown == (321, 241)
        tab._release_player()
        tab.destroy()
    finally:
        root.destroy()


def test_play_keeps_the_speed_of_the_video(ffmpeg_bin, tmp_path):
    import subprocess
    clip = tmp_path / "thirty.mp4"
    subprocess.run([ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip)],
                   check=True, capture_output=True)
    player = VideoPlayer(str(clip), fps=30.0)
    assert player.open()
    frames = []
    player.play(on_frame=frames.append)
    for _ in range(100):
        if frames:
            break
        time.sleep(0.02)
    started, first = time.monotonic(), len(frames)
    time.sleep(2.0)
    shown = len(frames) - first
    elapsed = time.monotonic() - started
    player.release()
    # 30 pictures a second, also where a wait comes back late (Windows).
    assert 0.85 * 30 * elapsed <= shown <= 30 * elapsed + 3, f"{shown} frames in {elapsed:.2f} s"


def test_the_build_leaves_numpy_out():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert "--exclude-module numpy" in (root / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
