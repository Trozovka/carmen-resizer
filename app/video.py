"""
Video probing, bitrate budget math, and ffmpeg command construction for
the Reduce and Split tabs. No GUI code here so it can be unit-tested
directly against generated sample videos.

Design choices (see README for the "why"):
- Single-pass, bitrate-capped encoding with libx264 "veryfast" preset —
  prioritizes turnaround time over squeezing out the last bit of
  compression efficiency, per the product spec.
- maxrate/bufsize cap peak bitrate so high-motion footage can't blow
  past the target size.
- Split always re-encodes every segment from scratch (never stream-copy)
  so each part starts with a real keyframe at frame 0 — cut points land
  exactly where requested regardless of the source's own keyframe
  spacing.
"""
import json
import os
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from app.debug_log import get_logger


def _no_window_kwargs() -> dict:
    """subprocess kwargs that stop a console window from flashing on
    screen when launching ffmpeg/ffprobe from the GUI on Windows (the
    packaged .exe has no console of its own, but Windows still pops one
    up for a console subprocess unless told not to)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


class UnsupportedVideoError(Exception):
    """Raised when a file can't be read as a video, or ffmpeg fails."""


class VideoProcessingError(Exception):
    """Raised when an ffmpeg encode invocation fails."""


@dataclass
class VideoInfo:
    duration: float          # seconds
    width: int               # raw stream width (pre-rotation)
    height: int              # raw stream height (pre-rotation)
    display_width: int       # width as actually displayed/played (post-rotation)
    display_height: int      # height as actually displayed/played (post-rotation)
    rotation: int            # normalized 0/90/180/270
    has_audio: bool


@dataclass
class CropBox:
    left: int
    top: int
    right: int
    bottom: int

    def normalized(self, w: int, h: int) -> "CropBox":
        left, right = sorted((self.left, self.right))
        top, bottom = sorted((self.top, self.bottom))
        left = max(0, min(left, w))
        right = max(0, min(right, w))
        top = max(0, min(top, h))
        bottom = max(0, min(bottom, h))
        # libx264 requires even width/height
        width = max(2, (right - left) // 2 * 2)
        height = max(2, (bottom - top) // 2 * 2)
        return CropBox(left, top, left + width, top + height)

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def is_degenerate(self) -> bool:
        return self.width < 2 or self.height < 2


RESOLUTION_CHOICES = ["Original", "1080p", "720p", "480p", "360p"]
_RESOLUTION_TARGET_PX = {"1080p": 1080, "720p": 720, "480p": 480, "360p": 360}

# Rough "looks acceptable" bitrate floor by short-edge resolution, used only
# to decide whether to warn the user that a target size is unrealistically
# small for the video's length/resolution.
_MIN_REASONABLE_KBPS = {1080: 2500, 720: 1200, 480: 600, 360: 350}
DEFAULT_AUDIO_KBPS = 96


def extract_rotation(video_stream: dict) -> int:
    """Reads rotation from either the classic MOV/MP4 'rotate' tag or the
    newer Display Matrix side_data (both are used in the wild depending on
    the camera/app that produced the file), normalized to 0/90/180/270."""
    rotation = 0

    tags = video_stream.get("tags", {}) or {}
    if "rotate" in tags:
        try:
            rotation = int(tags["rotate"])
        except (TypeError, ValueError):
            rotation = 0

    for side_data in video_stream.get("side_data_list", []) or []:
        if "rotation" in side_data:
            try:
                rotation = int(side_data["rotation"])
            except (TypeError, ValueError):
                pass

    rotation = rotation % 360
    if rotation < 0:
        rotation += 360
    return rotation


def probe(ffprobe_path: str, path: str) -> VideoInfo:
    cmd = [ffprobe_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **_no_window_kwargs())
    except (subprocess.TimeoutExpired, OSError) as e:
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}' — is it a valid video file?") from e

    if result.returncode != 0 or not result.stdout.strip():
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}' — is it a valid video file?")

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}' — is it a valid video file?") from e

    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise UnsupportedVideoError(f"'{Path(path).name}' has no video stream.")
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration_raw = data.get("format", {}).get("duration") or video_stream.get("duration") or "0"
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        duration = 0.0

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise UnsupportedVideoError(f"'{Path(path).name}' has an invalid video stream.")

    rotation = extract_rotation(video_stream)

    if rotation in (90, 270):
        display_width, display_height = height, width
    else:
        display_width, display_height = width, height

    return VideoInfo(
        duration=duration,
        width=width,
        height=height,
        display_width=display_width,
        display_height=display_height,
        rotation=rotation,
        has_audio=audio_stream is not None,
    )


def extract_frame_at(ffmpeg_path: str, input_path: str, out_image_path: str, timestamp: float) -> None:
    """Grabs one frame at an exact timestamp, correctly oriented (ffmpeg's
    default auto-rotate applies the same rotation metadata the encode
    step will). Shared by the initial preview grab and by trim-handle
    scrubbing, which needs a frame at whatever time the handle is
    currently at."""
    cmd = [
        ffmpeg_path, "-y",
        "-ss", f"{max(0.0, timestamp):.3f}",
        "-i", input_path,
        "-frames:v", "1",
        "-q:v", "2",
        out_image_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **_no_window_kwargs())
    if result.returncode != 0 or not Path(out_image_path).is_file():
        raise UnsupportedVideoError(f"Could not extract a preview frame from '{Path(input_path).name}'.")


def extract_preview_frame(ffmpeg_path: str, input_path: str, out_image_path: str, info: VideoInfo) -> None:
    """Grabs one representative frame near the start of the video."""
    timestamp = min(1.0, info.duration * 0.1) if info.duration > 0 else 0.0
    extract_frame_at(ffmpeg_path, input_path, out_image_path, timestamp)


def compute_bitrate_kbps(target_mb: float, duration_s: float, has_audio: bool,
                          audio_kbps: int = DEFAULT_AUDIO_KBPS) -> dict:
    """Solves for the video bitrate (kbps) that lands the encode at/just
    under target_mb, given how long the clip is and whether it has audio."""
    if duration_s <= 0:
        duration_s = 0.1
    target_bits = target_mb * 1024 * 1024 * 8
    usable_bits = target_bits * 0.97  # leave ~3% headroom for container overhead
    audio_bits = (audio_kbps * 1000 * duration_s) if has_audio else 0
    video_bits = usable_bits - audio_bits
    if video_bits <= 0:
        # Audio alone would roughly consume the whole budget at this length;
        # still produce something rather than failing outright.
        video_bits = usable_bits * 0.5
    video_kbps = max(50, int(video_bits / duration_s / 1000))
    return {"video_kbps": video_kbps, "audio_kbps": audio_kbps if has_audio else 0}


def unrealistic_target_warning(video_kbps: int, resolution_label: str, display_width: int,
                                display_height: int) -> str | None:
    short_edge = min(display_width, display_height)
    bucket = min(_MIN_REASONABLE_KBPS, key=lambda k: abs(k - short_edge))
    if resolution_label != "Original" and resolution_label in _RESOLUTION_TARGET_PX:
        bucket = min(_MIN_REASONABLE_KBPS, key=lambda k: abs(k - _RESOLUTION_TARGET_PX[resolution_label]))
    reasonable = _MIN_REASONABLE_KBPS[bucket]
    if video_kbps < reasonable * 0.35:
        return (
            "This target size is very small for the video's length and resolution — "
            "the result will likely look blocky. Try a lower output resolution, "
            "or split the video into parts instead."
        )
    return None


def choose_resolution_and_bitrate(target_mb: float, duration_s: float, has_audio: bool, display_width: int,
                                   display_height: int, audio_kbps: int = DEFAULT_AUDIO_KBPS) -> dict:
    """
    Automatically picks an output resolution instead of asking the user:
    the bitrate budget for target_mb/duration is fixed regardless of
    resolution, so a lower resolution spreads the same bits over fewer
    pixels and looks better. Starting from Original, steps down through
    1080p/720p/480p/360p until unrealistic_target_warning no longer
    flags the result as likely-blocky. If even 360p is still flagged,
    uses 360p anyway (best effort) rather than refusing.
    """
    bitrate = compute_bitrate_kbps(target_mb, duration_s, has_audio, audio_kbps)
    chosen_label = RESOLUTION_CHOICES[-1]  # 360p, the final fallback

    for label in RESOLUTION_CHOICES:
        if unrealistic_target_warning(bitrate["video_kbps"], label, display_width, display_height) is None:
            chosen_label = label
            break

    return {
        "resolution_label": chosen_label,
        "video_kbps": bitrate["video_kbps"],
        "audio_kbps": bitrate["audio_kbps"],
    }


def _scale_dims(current_w: int, current_h: int, target_short_edge_px: int) -> tuple[int, int]:
    """Computed in Python (not as a dynamic ffmpeg expression) against the
    known post-crop dimensions -- avoids needing to escape commas inside
    ffmpeg filter expressions, which is easy to get subtly wrong."""
    short_edge = min(current_w, current_h)
    if short_edge <= target_short_edge_px:
        return current_w, current_h  # already smaller/equal -- don't upscale
    if current_w <= current_h:
        new_w = target_short_edge_px
        new_h = -2  # ffmpeg: auto, kept even
    else:
        new_h = target_short_edge_px
        new_w = -2
    return new_w, new_h


def _build_filters(crop_box: CropBox | None, resolution_label: str | None,
                    source_width: int = 0, source_height: int = 0) -> list[str]:
    filters = []
    working_w, working_h = source_width, source_height

    if crop_box and not crop_box.is_degenerate():
        filters.append(f"crop={crop_box.width}:{crop_box.height}:{crop_box.left}:{crop_box.top}")
        working_w, working_h = crop_box.width, crop_box.height

    if resolution_label and resolution_label != "Original" and working_w and working_h:
        target_px = _RESOLUTION_TARGET_PX.get(resolution_label)
        if target_px:
            new_w, new_h = _scale_dims(working_w, working_h, target_px)
            if (new_w, new_h) != (working_w, working_h):
                filters.append(f"scale={new_w}:{new_h}")

    return filters


def _rate_control_args(video_kbps: int) -> list[str]:
    """Single-pass libx264 with just -b:v is only a loose average-bitrate
    HINT -- x264's ABR rate control can legitimately land well above it
    on high-motion/complex footage (nothing actually caps it tightly) and
    well below it on simple/static footage (nothing forces it to spend
    the full budget). Setting maxrate/bufsize equal to the target and
    forcing HRD-compliant CBR (which pads the bitstream to hold the
    bitrate steady regardless of content complexity) is the standard way
    to make a single-pass encode actually land close to a target size in
    both directions, without the cost of a real two-pass encode."""
    return [
        "-b:v", f"{video_kbps}k",
        "-maxrate", f"{video_kbps}k",
        "-bufsize", f"{video_kbps}k",
        "-x264-params", "nal-hrd=cbr:force-cfr=1",
    ]


def build_reduce_command(ffmpeg_path: str, input_path: str, output_path: str, video_kbps: int,
                          audio_kbps: int, has_audio: bool, crop_box: CropBox | None = None,
                          resolution_label: str | None = None, source_width: int = 0,
                          source_height: int = 0, trim_start: float = 0.0,
                          trim_duration: float | None = None) -> list[str]:
    filters = _build_filters(crop_box, resolution_label, source_width, source_height)

    cmd = [ffmpeg_path, "-y"]
    if trim_start > 0:
        cmd += ["-ss", f"{trim_start:.3f}"]
    cmd += ["-i", input_path]
    if trim_duration is not None:
        cmd += ["-t", f"{trim_duration:.3f}"]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", *_rate_control_args(video_kbps), "-pix_fmt", "yuv420p"]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
    else:
        cmd += ["-an"]
    cmd += [output_path]
    return cmd


def build_split_segment_command(ffmpeg_path: str, input_path: str, output_path: str, start_s: float,
                                 duration_s: float, video_kbps: int, audio_kbps: int, has_audio: bool,
                                 crop_box: CropBox | None = None) -> list[str]:
    filters = _build_filters(crop_box, resolution_label=None)

    cmd = [ffmpeg_path, "-y", "-ss", f"{start_s:.3f}", "-i", input_path, "-t", f"{duration_s:.3f}"]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", *_rate_control_args(video_kbps),
        "-pix_fmt", "yuv420p",
        "-force_key_frames", "expr:eq(n,0)",  # belt-and-suspenders: frame 0 of every segment is a keyframe
    ]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
    else:
        cmd += ["-an"]
    cmd += [output_path]
    return cmd


def reasonable_default_kbps(display_width: int, display_height: int) -> int:
    """Used by Split's modes, which don't have a resolution/quality picker —
    a sane default bitrate for the source's own resolution."""
    short_edge = min(display_width, display_height)
    bucket = min(_MIN_REASONABLE_KBPS, key=lambda k: abs(k - short_edge))
    return _MIN_REASONABLE_KBPS[bucket]


def compute_equal_split_points(total_duration: float, num_parts: int) -> list[tuple[float, float]]:
    num_parts = max(1, num_parts)
    part_duration = total_duration / num_parts
    return [(round(i * part_duration, 3), round(part_duration, 3)) for i in range(num_parts)]


def compute_size_based_split(total_duration: float, target_mb_per_part: float, has_audio: bool,
                              video_kbps: int, audio_kbps: int = DEFAULT_AUDIO_KBPS) -> list[tuple[float, float]]:
    """Cuts into parts of part_duration each (the length that lands right at
    target_mb_per_part at video_kbps), with only the final part shorter as
    the leftover remainder.

    Deliberately NOT compute_equal_split_points(total, ceil(total/part_duration))
    -- dividing the total EVENLY across that many parts systematically makes
    every part shorter than part_duration (that's what ceil() rounding up
    the count means), so every part would land well under target_mb instead
    of near it. E.g. a 40s video needing a 35s part_duration would ceil to 2
    parts, then split evenly into two 20s parts -- each ~43% of the target
    size instead of ~100%."""
    total_kbps = video_kbps + (audio_kbps if has_audio else 0)
    target_bits = target_mb_per_part * 1024 * 1024 * 8 * 0.97
    part_duration = target_bits / (total_kbps * 1000) if total_kbps > 0 else total_duration
    if part_duration <= 0:
        part_duration = total_duration

    points = []
    t = 0.0
    while t < total_duration - 1e-6:
        duration = min(part_duration, total_duration - t)
        points.append((round(t, 3), round(duration, 3)))
        t += part_duration
    if not points:
        points = [(0.0, round(total_duration, 3))]
    return points


def run_ffmpeg_with_progress(cmd: list[str], duration_s: float, on_progress=None) -> None:
    """Runs an ffmpeg command, calling on_progress(percent: float) as it
    reports progress. Raises VideoProcessingError on failure.

    stderr is drained concurrently on a background thread while the main
    thread reads stdout for progress -- ffmpeg writes a non-trivial
    amount to stderr (codec/startup info) even with -nostats, and stdout
    and stderr are separate OS pipes with a limited buffer. Reading only
    stdout while nothing drains stderr risks ffmpeg blocking on a full
    stderr pipe mid-encode, which looks exactly like the whole thing
    hanging/freezing.
    """
    progressed_cmd = cmd[:-1] + ["-progress", "pipe:1", "-nostats"] + [cmd[-1]]
    get_logger().info("Running ffmpeg (target duration=%.2fs): %s", duration_s, " ".join(progressed_cmd))
    try:
        proc = subprocess.Popen(
            progressed_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
            **_no_window_kwargs(),
        )
    except OSError as e:
        raise VideoProcessingError(f"Could not start ffmpeg: {e}") from e

    stderr_lines: list[str] = []

    def _drain_stderr():
        for line in proc.stderr:
            stderr_lines.append(line)

    # `with proc` closes both pipes (and waits) on the way out; otherwise each
    # encode leaves two file handles open until the GC happens to collect them.
    with proc:
        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms=") and duration_s > 0 and on_progress:
                try:
                    microseconds = int(line.split("=", 1)[1])
                    pct = max(0.0, min(100.0, (microseconds / 1_000_000) / duration_s * 100))
                    on_progress(pct)
                except ValueError:
                    pass

        proc.wait()
        stderr_thread.join(timeout=5)
    stderr_output = "".join(stderr_lines)
    if proc.returncode != 0:
        raise VideoProcessingError(f"ffmpeg failed:\n{stderr_output[-2000:]}")
    if on_progress:
        on_progress(100.0)
