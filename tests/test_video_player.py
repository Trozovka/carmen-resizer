import time

from PIL import Image

from app.video_player import VideoPlayer, _apply_rotation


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


def test_release_stops_playback_and_frees_capture(sample_video_long_path):
    player = VideoPlayer(sample_video_long_path)
    player.open()
    frames = []
    player.play(on_frame=frames.append)
    time.sleep(0.3)
    player.release()
    count_at_release = len(frames)
    time.sleep(0.4)
    assert len(frames) == count_at_release
    assert player._cap is None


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


# --- rotation correction (OpenCV doesn't auto-rotate like ffmpeg does) -----

def test_apply_rotation_0_is_noop():
    img = Image.new("RGB", (100, 50))
    result = _apply_rotation(img, 0)
    assert result.size == (100, 50)


def test_apply_rotation_90_swaps_dimensions():
    img = Image.new("RGB", (100, 50))
    result = _apply_rotation(img, 90)
    assert result.size == (50, 100)


def test_apply_rotation_270_swaps_dimensions():
    img = Image.new("RGB", (100, 50))
    result = _apply_rotation(img, 270)
    assert result.size == (50, 100)


def test_apply_rotation_180_keeps_dimensions():
    img = Image.new("RGB", (100, 50))
    result = _apply_rotation(img, 180)
    assert result.size == (100, 50)


def test_apply_rotation_90_and_270_are_opposite_directions():
    # A pixel distinctly placed in one corner should end up in different
    # positions for 90 vs 270 -- confirms these aren't accidentally the
    # same rotation (a real risk when hand-picking PIL's ROTATE_*
    # constants). Expected positions verified directly against PIL's
    # actual transpose() behavior, not derived by hand.
    img = Image.new("RGB", (4, 2), color=(0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0))  # top-left marker

    r90 = _apply_rotation(img, 90)
    r270 = _apply_rotation(img, 270)
    assert r90.size == (2, 4)
    assert r270.size == (2, 4)
    assert r90.getpixel((1, 0)) == (255, 0, 0)   # marker ends up in a different
    assert r270.getpixel((0, 3)) == (255, 0, 0)  # spot than r90 -- confirms opposite directions
