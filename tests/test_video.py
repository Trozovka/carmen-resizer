import os
import subprocess
import time
from unittest.mock import patch

import pytest

import app.video as video_mod
from app.video import (
    CropBox,
    UnsupportedVideoError,
    build_reduce_command,
    build_split_segment_command,
    choose_resolution_and_bitrate,
    compute_bitrate_kbps,
    compute_equal_split_points,
    compute_size_based_split,
    extract_preview_frame,
    extract_rotation,
    probe,
    reasonable_default_kbps,
    run_ffmpeg_with_progress,
    unrealistic_target_warning,
)


# --- probing ---------------------------------------------------------------

def test_probe_basic_properties(ffprobe_bin, sample_video_path):
    info = probe(ffprobe_bin, sample_video_path)
    assert info.duration == pytest.approx(6, abs=0.5)
    assert info.width == 1280 and info.height == 720
    assert info.display_width == 1280 and info.display_height == 720
    assert info.rotation == 0
    assert info.has_audio is True


def test_probe_detects_no_audio(ffprobe_bin, sample_video_no_audio_path):
    info = probe(ffprobe_bin, sample_video_no_audio_path)
    assert info.has_audio is False


def test_probe_invalid_file_raises_clear_error(ffprobe_bin, invalid_video_path):
    with pytest.raises(UnsupportedVideoError):
        probe(ffprobe_bin, invalid_video_path)


def test_probe_nonexistent_file_raises_clear_error(ffprobe_bin, tmp_path):
    with pytest.raises(UnsupportedVideoError):
        probe(ffprobe_bin, str(tmp_path / "does_not_exist.mp4"))


def test_probe_short_clip(ffprobe_bin, sample_video_short_path):
    info = probe(ffprobe_bin, sample_video_short_path)
    assert info.duration == pytest.approx(1, abs=0.3)


# --- rotation parsing (pure logic, synthetic ffprobe stream dicts) --------

def test_extract_rotation_from_classic_tag():
    stream = {"tags": {"rotate": "90"}}
    assert extract_rotation(stream) == 90


def test_extract_rotation_from_display_matrix_side_data():
    stream = {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}]}
    assert extract_rotation(stream) == 270  # -90 normalized into 0-360


def test_extract_rotation_defaults_to_zero():
    assert extract_rotation({}) == 0


def test_extract_rotation_handles_180():
    assert extract_rotation({"tags": {"rotate": "180"}}) == 180


def test_probe_swaps_display_dimensions_when_rotated(ffprobe_bin, sample_video_path, monkeypatch):
    # extract_rotation() itself (both the classic-tag and Display-Matrix
    # cases) is covered directly above with synthetic stream dicts. This
    # verifies probe()'s consumption of that value: it must swap
    # display_width/display_height for a 90/270 rotation. Using a real
    # rotated fixture file here would depend on this specific ffmpeg
    # build's metadata handling on encode/remux, which is a fixture
    # concern, not an app-logic one -- so the rotation value is injected
    # directly instead.
    import app.video as video_mod
    monkeypatch.setattr(video_mod, "extract_rotation", lambda stream: 90)

    info = probe(ffprobe_bin, sample_video_path)  # 1280x720, unrotated on disk
    assert info.rotation == 90
    assert info.width == 1280 and info.height == 720          # raw stream, unchanged
    assert info.display_width == 720 and info.display_height == 1280  # swapped for display


# --- preview frame extraction ----------------------------------------------

def test_extract_preview_frame_matches_display_dimensions(ffmpeg_bin, ffprobe_bin,
                                                             sample_video_path, tmp_path):
    # Invariant that matters for the GUI: whatever probe() reports as
    # display_width/display_height (post-rotation) is what the extracted
    # preview frame's actual pixel dimensions must match, since the user
    # draws their crop rectangle against this frame.
    info = probe(ffprobe_bin, sample_video_path)
    out = tmp_path / "frame.jpg"
    extract_preview_frame(ffmpeg_bin, sample_video_path, str(out), info)
    assert out.is_file()

    from PIL import Image
    with Image.open(out) as img:
        assert img.width == info.display_width
        assert img.height == info.display_height


# --- bitrate math ------------------------------------------------------

def test_compute_bitrate_kbps_reasonable_for_normal_target():
    result = compute_bitrate_kbps(target_mb=3, duration_s=30, has_audio=True)
    assert result["video_kbps"] > 0
    assert result["audio_kbps"] == 96
    # Sanity: total encoded bits should land close to (not exceed) target.
    total_kbps = result["video_kbps"] + result["audio_kbps"]
    estimated_mb = (total_kbps * 1000 * 30) / 8 / 1024 / 1024
    assert estimated_mb <= 3.05


def test_compute_bitrate_kbps_no_audio():
    result = compute_bitrate_kbps(target_mb=3, duration_s=30, has_audio=False)
    assert result["audio_kbps"] == 0
    with_audio = compute_bitrate_kbps(target_mb=3, duration_s=30, has_audio=True)
    assert result["video_kbps"] > with_audio["video_kbps"]  # no audio -> more budget for video


def test_compute_bitrate_kbps_floors_at_minimum():
    result = compute_bitrate_kbps(target_mb=0.01, duration_s=600, has_audio=True)
    assert result["video_kbps"] >= 50


def test_unrealistic_target_warning_fires_for_tiny_target():
    warning = unrealistic_target_warning(video_kbps=80, resolution_label="1080p",
                                          display_width=1920, display_height=1080)
    assert warning is not None
    assert "blocky" in warning.lower() or "small" in warning.lower()


def test_unrealistic_target_warning_silent_for_reasonable_target():
    warning = unrealistic_target_warning(video_kbps=2500, resolution_label="1080p",
                                          display_width=1920, display_height=1080)
    assert warning is None


# --- automatic resolution step-down ----------------------------------------

def test_choose_resolution_keeps_original_for_generous_target():
    result = choose_resolution_and_bitrate(target_mb=30, duration_s=60, has_audio=True,
                                            display_width=1920, display_height=1080)
    assert result["resolution_label"] == "Original"


def test_choose_resolution_steps_down_to_intermediate_resolution():
    # Neither the biggest nor the smallest target -- must land on a real
    # middle step (720p), proving this steps through the list rather than
    # just picking between the two extremes.
    result = choose_resolution_and_bitrate(target_mb=4, duration_s=60, has_audio=True,
                                            display_width=1920, display_height=1080)
    assert result["resolution_label"] == "720p"


def test_choose_resolution_falls_back_to_360p_for_extreme_target():
    result = choose_resolution_and_bitrate(target_mb=0.5, duration_s=300, has_audio=True,
                                            display_width=1920, display_height=1080)
    assert result["resolution_label"] == "360p"  # best effort even though still marginal


def test_choose_resolution_is_monotonic_as_target_shrinks():
    # As the target size shrinks, the chosen resolution should never step
    # back UP -- larger targets always get resolution >= smaller targets'.
    order = {"Original": 4, "1080p": 3, "720p": 2, "480p": 1, "360p": 0}
    prev_rank = 5
    for mb in [30, 15, 8, 4, 2, 1, 0.5]:
        result = choose_resolution_and_bitrate(target_mb=mb, duration_s=60, has_audio=True,
                                                display_width=1920, display_height=1080)
        rank = order[result["resolution_label"]]
        assert rank <= prev_rank, f"target {mb}MB picked a HIGHER resolution than a larger target did"
        prev_rank = rank


def test_choose_resolution_returns_matching_bitrate():
    result = choose_resolution_and_bitrate(target_mb=3, duration_s=30, has_audio=False,
                                            display_width=1280, display_height=720)
    direct = compute_bitrate_kbps(3, 30, False)
    assert result["video_kbps"] == direct["video_kbps"]
    assert result["audio_kbps"] == 0


# --- actual encode: reduce ----------------------------------------------

def test_reduce_encode_hits_target_size(ffmpeg_bin, ffprobe_bin, sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)
    target_mb = 1.0
    bitrate = compute_bitrate_kbps(target_mb, info.duration, info.has_audio)

    out = tmp_path / "reduced.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"],
        has_audio=info.has_audio, resolution_label="720p",
        source_width=info.display_width, source_height=info.display_height,
    )
    run_ffmpeg_with_progress(cmd, info.duration)

    assert out.is_file()
    actual_mb = os.path.getsize(out) / 1024 / 1024
    # Bitrate-capped single-pass encoding is an estimate, not exact -- allow
    # reasonable tolerance, but it must not wildly overshoot the target.
    assert actual_mb <= target_mb * 1.35


def test_reduce_encode_downscales_resolution(ffmpeg_bin, ffprobe_bin, sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)  # 1280x720 source
    bitrate = compute_bitrate_kbps(1.0, info.duration, info.has_audio)

    out = tmp_path / "downscaled.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"],
        has_audio=info.has_audio, resolution_label="360p",
        source_width=info.display_width, source_height=info.display_height,
    )
    run_ffmpeg_with_progress(cmd, info.duration)

    out_info = probe(ffprobe_bin, str(out))
    assert min(out_info.width, out_info.height) == 360
    assert out_info.width % 2 == 0 and out_info.height % 2 == 0


def test_reduce_encode_with_auto_chosen_resolution(ffmpeg_bin, ffprobe_bin, sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)  # 1280x720
    choice = choose_resolution_and_bitrate(target_mb=0.3, duration_s=info.duration, has_audio=info.has_audio,
                                            display_width=info.display_width, display_height=info.display_height)
    assert choice["resolution_label"] != "Original"  # tiny target on a 720p, 6s clip should step down

    out = tmp_path / "auto_res.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_path, str(out),
        video_kbps=choice["video_kbps"], audio_kbps=choice["audio_kbps"], has_audio=info.has_audio,
        resolution_label=choice["resolution_label"],
        source_width=info.display_width, source_height=info.display_height,
    )
    run_ffmpeg_with_progress(cmd, info.duration)

    out_info = probe(ffprobe_bin, str(out))
    assert min(out_info.width, out_info.height) < min(info.display_width, info.display_height)


def test_reduce_encode_with_crop(ffmpeg_bin, ffprobe_bin, sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)
    bitrate = compute_bitrate_kbps(2.0, info.duration, info.has_audio)
    crop = CropBox(left=100, top=50, right=900, bottom=650)

    out = tmp_path / "reduced_cropped.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"],
        has_audio=info.has_audio, crop_box=crop,
    )
    run_ffmpeg_with_progress(cmd, info.duration)

    out_info = probe(ffprobe_bin, str(out))
    assert out_info.width == crop.normalized(info.width, info.height).width
    assert out_info.height == crop.normalized(info.width, info.height).height


def test_reduce_encode_no_audio_source_produces_no_audio_output(ffmpeg_bin, ffprobe_bin,
                                                                   sample_video_no_audio_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_no_audio_path)
    assert info.has_audio is False
    bitrate = compute_bitrate_kbps(1.0, info.duration, info.has_audio)

    out = tmp_path / "reduced_no_audio.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_no_audio_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"], has_audio=False,
    )
    run_ffmpeg_with_progress(cmd, info.duration)

    out_info = probe(ffprobe_bin, str(out))
    assert out_info.has_audio is False


def test_reduce_progress_callback_reaches_completion(ffmpeg_bin, ffprobe_bin, sample_video_short_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_short_path)
    bitrate = compute_bitrate_kbps(1.0, info.duration, info.has_audio)
    out = tmp_path / "progress_test.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_short_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"], has_audio=info.has_audio,
    )
    progress_values = []
    run_ffmpeg_with_progress(cmd, info.duration, on_progress=progress_values.append)
    assert progress_values[-1] == 100.0
    assert max(progress_values) == 100.0


# --- split -----------------------------------------------------------------

def test_compute_equal_split_points_count_and_coverage():
    points = compute_equal_split_points(total_duration=30.0, num_parts=4)
    assert len(points) == 4
    starts = [p[0] for p in points]
    durations = [p[1] for p in points]
    assert starts[0] == 0.0
    assert all(d == pytest.approx(7.5, abs=0.01) for d in durations)
    # segments should tile the full duration with no gaps
    assert starts[-1] + durations[-1] == pytest.approx(30.0, abs=0.05)


def test_compute_size_based_split_yields_parts_near_target():
    # 20s video, want ~1MB parts, at reasonable_default_kbps for 540p-ish
    kbps = reasonable_default_kbps(960, 540)
    points = compute_size_based_split(total_duration=20.0, target_mb_per_part=1.0,
                                       has_audio=True, video_kbps=kbps)
    assert len(points) >= 2  # a 20s clip at typical bitrates won't fit in one 1MB part
    total_covered = sum(d for _, d in points)
    assert total_covered == pytest.approx(20.0, abs=0.1)


def test_compute_size_based_split_parts_are_not_forced_equal_length():
    # Regression: each part is part_duration long and only the last part is
    # shorter (splitting evenly made every part undersized, e.g. 40 s at
    # 35 s/part gave two 20 s parts).
    kbps = reasonable_default_kbps(960, 540)  # 600 kbps
    total_kbps = kbps + 96  # + default audio kbps
    target_mb = 3.0
    target_bits = target_mb * 1024 * 1024 * 8 * 0.97
    expected_part_duration = target_bits / (total_kbps * 1000)  # ~35.07s

    points = compute_size_based_split(total_duration=40.0, target_mb_per_part=target_mb,
                                       has_audio=True, video_kbps=kbps)
    assert len(points) == 2
    assert points[0] == (0.0, pytest.approx(expected_part_duration, abs=0.01))
    # Second part is the short leftover remainder, NOT an equal 20s half.
    assert points[1][1] == pytest.approx(40.0 - expected_part_duration, abs=0.01)
    assert points[1][1] != pytest.approx(20.0, abs=1.0)


def test_compute_size_based_split_exact_multiple_yields_equal_full_parts():
    # When total_duration happens to divide evenly by part_duration, every
    # part (not just the first) should come out at full part_duration.
    kbps = reasonable_default_kbps(960, 540)
    total_kbps = kbps + 96
    target_mb = 3.0
    target_bits = target_mb * 1024 * 1024 * 8 * 0.97
    part_duration = target_bits / (total_kbps * 1000)

    points = compute_size_based_split(total_duration=part_duration * 2, target_mb_per_part=target_mb,
                                       has_audio=True, video_kbps=kbps)
    assert len(points) == 2
    assert points[0][1] == pytest.approx(part_duration, abs=0.01)
    assert points[1][1] == pytest.approx(part_duration, abs=0.01)


def test_split_encode_produces_correct_number_of_parts_with_exact_cuts(ffmpeg_bin, ffprobe_bin,
                                                                          sample_video_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_path)
    num_parts = 3
    points = compute_equal_split_points(info.duration, num_parts)
    kbps = reasonable_default_kbps(info.display_width, info.display_height)

    output_files = []
    for i, (start, duration) in enumerate(points):
        out = tmp_path / f"part_{i+1}.mp4"
        cmd = build_split_segment_command(
            ffmpeg_bin, sample_video_path, str(out), start_s=start, duration_s=duration,
            video_kbps=kbps, audio_kbps=96, has_audio=info.has_audio,
        )
        run_ffmpeg_with_progress(cmd, duration)
        output_files.append(out)

    assert len(output_files) == num_parts
    for i, f in enumerate(output_files):
        assert f.is_file()
        part_info = probe(ffprobe_bin, str(f))
        expected_duration = points[i][1]
        # Re-encoding each segment independently from t=0 guarantees a real
        # keyframe at frame 0 of every part -- duration should match the
        # requested cut point closely regardless of the source's own GOP
        # structure.
        assert part_info.duration == pytest.approx(expected_duration, abs=0.5)


def test_split_by_size_parts_are_near_target_mb(ffmpeg_bin, ffprobe_bin, sample_video_long_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_long_path)
    target_mb = 0.5
    kbps = reasonable_default_kbps(info.display_width, info.display_height)
    points = compute_size_based_split(info.duration, target_mb, info.has_audio, kbps)

    for i, (start, duration) in enumerate(points):
        out = tmp_path / f"sizepart_{i+1}.mp4"
        cmd = build_split_segment_command(
            ffmpeg_bin, sample_video_long_path, str(out), start_s=start, duration_s=duration,
            video_kbps=kbps, audio_kbps=96, has_audio=info.has_audio,
        )
        run_ffmpeg_with_progress(cmd, duration)
        actual_mb = os.path.getsize(out) / 1024 / 1024
        assert actual_mb <= target_mb * 1.5  # single-pass estimate tolerance
        is_last_part = (i == len(points) - 1)
        if not is_last_part:
            # Full-length (non-remainder) parts must actually land NEAR the
            # target, not just under some loose ceiling -- this is what
            # catches the "parts came out at 43% of target" regression.
            assert actual_mb >= target_mb * 0.75


def test_split_segment_command_uses_cbr_rate_control(ffmpeg_bin, ffprobe_bin, sample_video_long_path, tmp_path):
    """Confirms the CBR/maxrate/bufsize accuracy fix applied to Reduce
    Video's build_reduce_command is genuinely present in
    build_split_segment_command too, not just assumed to have carried
    over -- checked directly against the built command's argv."""
    info = probe(ffprobe_bin, sample_video_long_path)
    kbps = reasonable_default_kbps(info.display_width, info.display_height)
    cmd = build_split_segment_command(
        ffmpeg_bin, sample_video_long_path, str(tmp_path / "out.mp4"), start_s=0, duration_s=5,
        video_kbps=kbps, audio_kbps=96, has_audio=info.has_audio,
    )
    assert f"{kbps}k" in cmd  # -b:v value
    assert "-maxrate" in cmd and cmd[cmd.index("-maxrate") + 1] == f"{kbps}k"
    assert "-bufsize" in cmd and cmd[cmd.index("-bufsize") + 1] == f"{kbps}k"
    assert "-x264-params" in cmd
    assert "nal-hrd=cbr" in cmd[cmd.index("-x264-params") + 1]


def test_first_frame_of_each_split_part_is_keyframe(ffmpeg_bin, ffprobe_bin, sample_video_long_path, tmp_path):
    """Directly verifies the 'exact cut points regardless of source
    keyframe spacing' requirement by checking pict_type of frame 0."""
    info = probe(ffprobe_bin, sample_video_long_path)
    points = compute_equal_split_points(info.duration, 4)
    kbps = reasonable_default_kbps(info.display_width, info.display_height)

    for i, (start, duration) in enumerate(points):
        out = tmp_path / f"kf_part_{i+1}.mp4"
        cmd = build_split_segment_command(
            ffmpeg_bin, sample_video_long_path, str(out), start_s=start, duration_s=duration,
            video_kbps=kbps, audio_kbps=96, has_audio=info.has_audio,
        )
        run_ffmpeg_with_progress(cmd, duration)

        probe_cmd = [
            ffprobe_bin, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "frame=pict_type", "-of", "csv=p=0", "-read_intervals", "%+#1",
            str(out),
        ]
        result = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
        first_line = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
        first_frame_type = first_line.strip(",").strip()
        assert first_frame_type == "I", f"part {i+1} first frame was {first_frame_type!r}, expected I-frame"


# --- no console window on Windows ------------------------------------------

def test_no_window_kwargs_empty_on_non_windows():
    with patch.object(video_mod.os, "name", "posix"):
        assert video_mod._no_window_kwargs() == {}


def test_no_window_kwargs_sets_creationflags_on_windows():
    with patch.object(video_mod.os, "name", "nt"):
        kwargs = video_mod._no_window_kwargs()
        assert "creationflags" in kwargs


def test_probe_and_extract_and_run_pass_no_window_kwargs(ffprobe_bin, ffmpeg_bin, sample_video_short_path, tmp_path):
    # Confirms every subprocess call site actually spreads the flag in,
    # not just that the helper function itself is correct. Returns {}
    # (the real value on this platform) so the real subprocess calls
    # underneath still work -- creationflags is Windows-only and would
    # raise ValueError if actually passed on POSIX.
    with patch.object(video_mod, "_no_window_kwargs", return_value={}) as mock_flags:
        info = probe(ffprobe_bin, sample_video_short_path)
        out = tmp_path / "frame.jpg"
        extract_preview_frame(ffmpeg_bin, sample_video_short_path, str(out), info)
        cmd = build_reduce_command(ffmpeg_bin, sample_video_short_path, str(tmp_path / "out.mp4"),
                                    video_kbps=200, audio_kbps=0, has_audio=False)
        run_ffmpeg_with_progress(cmd, info.duration)
    assert mock_flags.call_count >= 3  # probe, extract_preview_frame, run_ffmpeg_with_progress each called it


# --- trim (length) -----------------------------------------------------

def test_build_reduce_command_with_trim_inserts_ss_and_t():
    cmd = build_reduce_command(
        "ffmpeg", "in.mp4", "out.mp4", video_kbps=500, audio_kbps=96, has_audio=True,
        trim_start=5.0, trim_duration=10.0,
    )
    assert "-ss" in cmd
    ss_idx = cmd.index("-ss")
    assert cmd[ss_idx + 1] == "5.000"
    i_idx = cmd.index("-i")
    assert ss_idx < i_idx, "-ss must come before -i for fast+accurate seeking"
    assert "-t" in cmd
    t_idx = cmd.index("-t")
    assert cmd[t_idx + 1] == "10.000"
    assert t_idx > i_idx, "-t (duration) is an output option, after -i"


def test_build_reduce_command_without_trim_has_no_ss_or_t():
    cmd = build_reduce_command(
        "ffmpeg", "in.mp4", "out.mp4", video_kbps=500, audio_kbps=96, has_audio=True,
    )
    assert "-ss" not in cmd
    assert "-t" not in cmd


def test_trimmed_encode_output_duration_matches_selected_range(ffmpeg_bin, ffprobe_bin,
                                                                  sample_video_long_path, tmp_path):
    info = probe(ffprobe_bin, sample_video_long_path)  # 20s source
    trim_start, trim_duration = 5.0, 8.0  # keep seconds 5-13

    out = tmp_path / "trimmed.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_long_path, str(out),
        video_kbps=800, audio_kbps=96, has_audio=info.has_audio,
        trim_start=trim_start, trim_duration=trim_duration,
    )
    run_ffmpeg_with_progress(cmd, trim_duration)

    out_info = probe(ffprobe_bin, str(out))
    assert out_info.duration == pytest.approx(trim_duration, abs=0.5)
    assert out_info.duration < info.duration


# --- real progress reporting + no-deadlock ----------------------------

def test_progress_reports_multiple_real_intermediate_datapoints(ffmpeg_bin, ffprobe_bin,
                                                                    sample_video_long_path, tmp_path):
    """Reproduces the 'looks frozen' complaint directly: runs a real
    encode long enough to matter and verifies progress genuinely moves
    through several distinct values on its way to 100, rather than
    jumping straight from nothing to done -- and that it completes at
    all within a sane time budget (the old code had a real deadlock
    risk from never draining stderr concurrently)."""
    info = probe(ffprobe_bin, sample_video_long_path)  # 20s
    bitrate = compute_bitrate_kbps(2.0, info.duration, info.has_audio)
    out = tmp_path / "progress_test.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_long_path, str(out),
        video_kbps=bitrate["video_kbps"], audio_kbps=bitrate["audio_kbps"], has_audio=info.has_audio,
    )

    # ffmpeg reports about twice a second. A fast computer finishes this
    # 20 s clip in a second or two and then gives only two or three
    # reports, which made this test depend on the computer's speed. Reading
    # the input at 4x speed fixes the run at about 5 s on any computer.
    i = cmd.index("-i")
    cmd[i:i] = ["-readrate", "4"]

    progress_values = []
    start = time.monotonic()
    run_ffmpeg_with_progress(cmd, info.duration, on_progress=progress_values.append)
    elapsed = time.monotonic() - start

    assert elapsed < 30, f"encode took {elapsed:.1f}s -- possible deadlock/hang"
    distinct_values = sorted(set(round(v) for v in progress_values))
    assert len(distinct_values) >= 4, f"expected several real intermediate progress points, got {distinct_values}"
    assert progress_values == sorted(progress_values), "progress must never move backwards"
    assert progress_values[-1] == 100.0


def test_run_ffmpeg_with_progress_does_not_deadlock_on_noisy_stderr(ffmpeg_bin, ffprobe_bin,
                                                                       sample_video_long_path, tmp_path):
    """Directly targets the deadlock scenario: pass an ffmpeg log level
    that produces heavy stderr output (verbose) during a real encode,
    which is exactly the condition that would fill an undrained stderr
    pipe and hang the old implementation."""
    info = probe(ffprobe_bin, sample_video_long_path)
    out = tmp_path / "noisy.mp4"
    cmd = [
        ffmpeg_bin, "-y", "-v", "verbose", "-i", sample_video_long_path,
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", "500k",
        "-pix_fmt", "yuv420p", "-an", str(out),
    ]
    start = time.monotonic()
    run_ffmpeg_with_progress(cmd, info.duration)
    elapsed = time.monotonic() - start
    assert elapsed < 30, f"encode with verbose stderr took {elapsed:.1f}s -- likely deadlocked"
    assert out.is_file()


# --- target-size accuracy across varied content complexity ------------

def _make_lavfi_video(ffmpeg_bin, out_path, filter_name, extra_opts, duration=12,
                       size="960x540", fps=24, with_audio=True):
    opts = dict(extra_opts)
    opts["s"] = size
    opts["r"] = str(fps)
    lavfi = f"{filter_name}=" + ":".join(f"{k}={v}" for k, v in opts.items())
    cmd = [ffmpeg_bin, "-y", "-f", "lavfi", "-i", lavfi, "-t", str(duration)]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd += [str(out_path)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def varied_complexity_videos(ffmpeg_bin, tmp_path):
    """Three deliberately different stress cases: near-zero motion/
    complexity (undershoot risk under loose ABR), very high entropy
    (overshoot risk under loose ABR), and an in-between case."""
    sources = {
        "flat_static": ("color", {"c": "blue"}),
        "high_motion_complex": ("mandelbrot", {}),
        "medium": ("testsrc", {}),
    }
    paths = {}
    for name, (filt, opts) in sources.items():
        out = tmp_path / f"{name}.mp4"
        _make_lavfi_video(ffmpeg_bin, out, filt, opts, duration=12)
        paths[name] = str(out)
    return paths


@pytest.mark.parametrize("target_mb", [1.5, 4.0])
def test_reduce_hits_target_size_within_tolerance_across_content_types(
    ffmpeg_bin, ffprobe_bin, varied_complexity_videos, tmp_path, target_mb,
):
    """Direct regression test for the reported bug: a 12MB target landing
    at 78MB (way over, high-motion content) or 6.53MB (way under, simple
    content). Every content type at every target here must land within
    +/-15%, in both directions -- not just avoid one failure mode."""
    for name, path in varied_complexity_videos.items():
        info = probe(ffprobe_bin, path)
        choice = choose_resolution_and_bitrate(
            target_mb, info.duration, info.has_audio, info.display_width, info.display_height,
        )
        out = tmp_path / f"out_{name}_{target_mb}.mp4"
        cmd = build_reduce_command(
            ffmpeg_bin, path, str(out),
            video_kbps=choice["video_kbps"], audio_kbps=choice["audio_kbps"], has_audio=info.has_audio,
            resolution_label=choice["resolution_label"],
            source_width=info.display_width, source_height=info.display_height,
        )
        run_ffmpeg_with_progress(cmd, info.duration)

        actual_mb = out.stat().st_size / 1024 / 1024
        pct_off = abs(actual_mb - target_mb) / target_mb * 100
        assert pct_off <= 15, (
            f"{name} at target {target_mb}MB landed at {actual_mb:.2f}MB ({pct_off:.1f}% off) -- "
            f"resolution={choice['resolution_label']}"
        )


def test_reduce_command_uses_tight_cbr_rate_control_not_loose_abr():
    """Confirms the actual fix, not just its effect: maxrate/bufsize must
    equal the target bitrate (not some looser multiple of it) and CBR
    must be forced, otherwise single-pass libx264 can drift arbitrarily
    far from the target on either simple or complex content."""
    cmd = build_reduce_command(
        "ffmpeg", "in.mp4", "out.mp4", video_kbps=1000, audio_kbps=96, has_audio=True,
    )
    assert "-crf" not in cmd, "CRF is quality-targeted, not size-targeted -- must not be used here"

    b_idx = cmd.index("-b:v")
    maxrate_idx = cmd.index("-maxrate")
    bufsize_idx = cmd.index("-bufsize")
    assert cmd[b_idx + 1] == "1000k"
    assert cmd[maxrate_idx + 1] == "1000k"
    assert cmd[bufsize_idx + 1] == "1000k"

    params_idx = cmd.index("-x264-params")
    assert "nal-hrd=cbr" in cmd[params_idx + 1]


def test_trimmed_reduce_uses_trimmed_duration_for_bitrate_not_full_length(
    ffmpeg_bin, ffprobe_bin, sample_video_long_path, tmp_path,
):
    """Item (b): if bitrate were computed against the ORIGINAL full
    duration while the actual output is trimmed shorter, the output
    would be undershot (too few bits spent over too short a clip)."""
    info = probe(ffprobe_bin, sample_video_long_path)  # 20s
    target_mb = 2.0
    trim_duration = 5.0  # much shorter than the 20s full length

    # Bitrate computed the WRONG way (against full duration) for comparison.
    wrong_choice = choose_resolution_and_bitrate(
        target_mb, info.duration, info.has_audio, info.display_width, info.display_height,
    )
    # Bitrate computed the RIGHT way (against trimmed duration) -- this is
    # what reduce_tab.py actually does.
    right_choice = choose_resolution_and_bitrate(
        target_mb, trim_duration, info.has_audio, info.display_width, info.display_height,
    )
    assert right_choice["video_kbps"] > wrong_choice["video_kbps"], (
        "a shorter trimmed duration must produce a HIGHER bitrate for the same target size"
    )

    out = tmp_path / "trimmed_size_check.mp4"
    cmd = build_reduce_command(
        ffmpeg_bin, sample_video_long_path, str(out),
        video_kbps=right_choice["video_kbps"], audio_kbps=right_choice["audio_kbps"], has_audio=info.has_audio,
        trim_start=2.0, trim_duration=trim_duration,
    )
    run_ffmpeg_with_progress(cmd, trim_duration)

    actual_mb = out.stat().st_size / 1024 / 1024
    assert abs(actual_mb - target_mb) / target_mb <= 0.15
