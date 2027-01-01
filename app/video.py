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
import math
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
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


class VideoStopped(VideoProcessingError):
    """The user pressed Stop (or closed the program): ffmpeg was ended."""


# Split Video: a part must be at least this long, and more parts than
# MANY_PARTS are asked about first.
MIN_PART_SECONDS = 1.0
MANY_PARTS = 20


@dataclass(frozen=True)
class Hdr:
    """How the picture of an HDR video is stored (see read_hdr)."""
    transfer: str            # "arib-std-b67" (HLG) or "smpte2084" (PQ, HDR10)
    matrix: str              # "bt2020nc" or "bt2020c"
    peak_nits: float         # the brightest light in the video


@dataclass
class VideoInfo:
    duration: float          # seconds
    width: int               # raw stream width (pre-rotation)
    height: int              # raw stream height (pre-rotation)
    display_width: int       # width as actually displayed/played (post-rotation)
    display_height: int      # height as actually displayed/played (post-rotation)
    rotation: int            # normalized 0/90/180/270
    has_audio: bool
    fps: float = 30.0        # pictures a second
    creation_time: str | None = None  # when it was filmed (UTC), None when the file does not say
    video_kbps: int = 0      # bitrate of the picture in the file, 0 when unknown
    file_bytes: int = 0      # size of the file
    hdr: Hdr | None = None   # None: a normal video, or HDR that cannot be read with certainty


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


# --- HDR video to normal colours ------------------------------------------
#
# A phone stores HDR in 10 bits with its own brightness curve (HLG on an
# iPhone, PQ on others) and wide colours. Put into a normal 8-bit file as
# it is, it looks pale on a screen that does not know HDR. So the picture
# is turned into light, brought into the range of a normal screen and
# stored with the normal (BT.709) curve, colours and marks.

HDR_WHITE_NITS = 203.0        # white paper in HDR video (ITU-R BT.2408): becomes the white of normal video
HDR_USUAL_PEAK_NITS = 1000.0  # the brightest light of HLG, and of PQ when the file does not say
_TONE_KNEE = 0.3              # darker than this (part of white) keeps its brightness; lights above are pressed together
# Dolby Vision over a base: which base its number promises. Number 0 has no base that can be shown alone.
_DOVI_BASE = {1: "smpte2084", 4: "arib-std-b67", 6: "smpte2084"}


def _ratio(value) -> float:
    """"10000000/10000" or 1000 as a number; 0.0 when it cannot be read."""
    try:
        a, _, b = str(value).partition("/")
        return float(a) / float(b or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def read_hdr(stream: dict) -> Hdr | None:
    """HDR as the file itself marks it. None when it is a normal video,
    or when a mark is missing or does not fit the others: then nothing
    is guessed and the video is treated like a normal one."""
    transfer, matrix = stream.get("color_transfer"), stream.get("color_space")
    if transfer not in ("arib-std-b67", "smpte2084"):
        return None
    if stream.get("color_primaries") != "bt2020" or matrix not in ("bt2020nc", "bt2020c"):
        return None
    brightest = mastered = 0.0
    for side in stream.get("side_data_list") or []:
        if "dv_bl_signal_compatibility_id" in side and _DOVI_BASE.get(side["dv_bl_signal_compatibility_id"]) != transfer:
            return None
        brightest = _ratio(side.get("max_content", 0)) or brightest
        mastered = _ratio(side.get("max_luminance", 0)) or mastered
    peak = HDR_USUAL_PEAK_NITS
    if transfer == "smpte2084" and (brightest or mastered) > 0:
        peak = min(10000.0, max(400.0, brightest or mastered))
    return Hdr(transfer, matrix, peak)


@lru_cache(maxsize=4)
def _has_hdr_filters(ffmpeg_path: str) -> bool:
    """The ffmpeg in the Windows program has both filters. The Linux
    program uses the ffmpeg of the system, which may lack them."""
    try:
        out = subprocess.run([ffmpeg_path, "-hide_banner", "-filters"], capture_output=True, text=True,
                             timeout=30, **_no_window_kwargs()).stdout
    except (subprocess.TimeoutExpired, OSError):
        return False
    names = {line.split()[1] for line in out.splitlines() if len(line.split()) > 2}
    return {"zscale", "tonemap"} <= names


def hdr_to_convert(ffmpeg_path: str, info: VideoInfo) -> Hdr | None:
    """What to give as `hdr` to the commands below: None for a normal video."""
    return info.hdr if info.hdr is not None and _has_hdr_filters(ffmpeg_path) else None


def hdr_filters(hdr: Hdr) -> list[str]:
    """ffmpeg filters that turn the HDR picture into a normal one. They
    work in light, pixel by pixel, which takes time: put them after the
    filters that make the picture smaller."""
    return [
        f"zscale=tin={hdr.transfer}:pin=bt2020:min={hdr.matrix}:t=linear:p=bt709:npl={HDR_WHITE_NITS:g}",
        "format=gbrpf32le",
        f"tonemap=mobius:param={_TONE_KNEE:g}:peak={hdr.peak_nits / HDR_WHITE_NITS:.3f}:desat=0",
        "zscale=p=bt709:t=bt709:m=bt709:r=tv",
        "format=yuv420p",
        "sidedata=mode=delete",   # the HDR notes that came with each frame
    ]


_NORMAL_COLOUR_MARKS = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                        "-color_range", "tv"]


def filming_time(format_tags: dict) -> str | None:
    """When the video was filmed, from the file's own tags, as UTC in the
    form ffmpeg writes back ("2025-03-04T05:06:07.000000Z"). None when the
    file does not say or the date cannot be read."""
    tags = {str(k).lower(): v for k, v in (format_tags or {}).items()}
    for key in ("creation_time", "com.apple.quicktime.creationdate"):
        text = str(tags.get(key) or "").strip()
        if not text:
            continue
        try:
            when = datetime.fromisoformat(text)
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return None


def _metadata_args(creation_time: str | None) -> list[str]:
    """Output options for the file's own details. None of the original's
    tags are copied, so the place where it was filmed (GPS position) is
    not in the new file. Only the filming date is written back."""
    args = ["-map_metadata", "-1"]
    if creation_time:
        args += ["-metadata", f"creation_time={creation_time}"]
    return args


def _parse_fps(text) -> float:
    """"30/1" or "29.97" as a number; 0.0 when it cannot be read."""
    try:
        if "/" in str(text):
            a, b = str(text).split("/", 1)
            value = float(a) / float(b)
        else:
            value = float(text)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0
    return value if 1.0 <= value <= 240.0 else 0.0


def probe(ffprobe_path: str, path: str) -> VideoInfo:
    cmd = [ffprobe_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **_no_window_kwargs())
    except (subprocess.TimeoutExpired, OSError) as e:
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}'. Is it a video file?") from e

    if result.returncode != 0 or not result.stdout.strip():
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}'. Is it a video file?")

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise UnsupportedVideoError(f"Could not read '{Path(path).name}'. Is it a video file?") from e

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
    try:
        file_bytes = int(data.get("format", {}).get("size") or os.path.getsize(path))
    except (TypeError, ValueError, OSError):
        file_bytes = 0
    video_kbps = _kbps(video_stream.get("bit_rate"))
    if not video_kbps:
        total = _kbps(data.get("format", {}).get("bit_rate"))
        if not total and file_bytes and duration > 0:
            total = int(file_bytes * 8 / duration / 1000)
        audio = _kbps((audio_stream or {}).get("bit_rate")) or (DEFAULT_AUDIO_KBPS if audio_stream else 0)
        video_kbps = max(0, total - audio)
    fps = _parse_fps(video_stream.get("avg_frame_rate")) or _parse_fps(video_stream.get("r_frame_rate")) or 30.0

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
        fps=fps,
        creation_time=filming_time(data.get("format", {}).get("tags")),
        video_kbps=video_kbps,
        file_bytes=file_bytes,
        hdr=read_hdr(video_stream),
    )


def _kbps(bits_per_second) -> int:
    try:
        return max(0, int(int(bits_per_second) / 1000))
    except (TypeError, ValueError):
        return 0


def extract_frame_at(ffmpeg_path: str, input_path: str, out_image_path: str, timestamp: float,
                     hdr: Hdr | None = None) -> None:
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
        *(["-vf", ",".join(hdr_filters(hdr))] if hdr else []),
        "-q:v", "2",
        out_image_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **_no_window_kwargs())
    if result.returncode != 0 or not Path(out_image_path).is_file():
        raise UnsupportedVideoError(f"Could not get a preview picture from '{Path(input_path).name}'.")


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
            "This target size is very small for the length of the video. "
            "The picture will likely look blocky. Use a larger size, trim the "
            "video, or split it into parts."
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
                          trim_duration: float | None = None, creation_time: str | None = None) -> list[str]:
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
    cmd += _metadata_args(creation_time)
    cmd += [output_path]
    return cmd


def build_split_segment_command(ffmpeg_path: str, input_path: str, output_path: str, start_s: float,
                                 duration_s: float, video_kbps: int, audio_kbps: int, has_audio: bool,
                                 crop_box: CropBox | None = None, creation_time: str | None = None,
                                 hdr: Hdr | None = None) -> list[str]:
    filters = _build_filters(crop_box, resolution_label=None)
    if hdr:
        filters += hdr_filters(hdr)

    cmd = [ffmpeg_path, "-y", "-ss", f"{start_s:.3f}", "-i", input_path, "-t", f"{duration_s:.3f}"]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", *_rate_control_args(video_kbps),
        "-pix_fmt", "yuv420p",
        "-force_key_frames", "expr:eq(n,0)",  # belt-and-suspenders: frame 0 of every segment is a keyframe
    ]
    if hdr:
        cmd += _NORMAL_COLOUR_MARKS
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
    else:
        cmd += ["-an"]
    cmd += _metadata_args(creation_time)
    cmd += [output_path]
    return cmd


def reasonable_default_kbps(display_width: int, display_height: int) -> int:
    """Used by Split's modes, which don't have a resolution/quality picker —
    a sane default bitrate for the source's own resolution."""
    short_edge = min(display_width, display_height)
    bucket = min(_MIN_REASONABLE_KBPS, key=lambda k: abs(k - short_edge))
    return _MIN_REASONABLE_KBPS[bucket]


SPLIT_MAX_KBPS = 50000  # a sane top for the picture of a part


def split_video_kbps(info: VideoInfo) -> int:
    """The picture bitrate for the parts of Split Video: the bitrate of
    the original, so the parts keep about its quality and together are
    about its size. A file that does not say uses a usual rate for its
    picture size."""
    if info.video_kbps > 0:
        return max(100, min(SPLIT_MAX_KBPS, info.video_kbps))
    return reasonable_default_kbps(info.display_width, info.display_height)


SPLIT_SIZE_ROOM = 0.95  # a part is aimed at 95% of the size asked, room for the file's own tables


def plan_split_by_size(info: VideoInfo, target_mb: float) -> tuple[list[tuple[float, float]], int]:
    """Split so each part is about target_mb: reckoned with the size of
    the FILE. The number of parts is the file size over the size asked;
    the parts are of equal length, and the picture bitrate is that of
    the original, lowered only when a part would go over the size.
    Returns (points, video kbps). One point means one part is enough."""
    kbps = split_video_kbps(info)
    if info.file_bytes <= 0:  # the size is not known: reckon with the bitrate
        return compute_size_based_split(info.duration, target_mb, info.has_audio, kbps), kbps
    part_bytes = target_mb * 1024 * 1024 * SPLIT_SIZE_ROOM
    parts = max(1, math.ceil(info.file_bytes / part_bytes))
    points = compute_equal_split_points(info.duration, parts)
    part_s = max(0.001, info.duration / parts)
    budget = part_bytes * 8 / part_s / 1000 - (DEFAULT_AUDIO_KBPS if info.has_audio else 0)
    return points, max(50, min(kbps, int(budget)))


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


def run_ffmpeg_with_progress(cmd: list[str], duration_s: float, on_progress=None, stop_event=None) -> None:
    """Runs an ffmpeg command, calling on_progress(percent: float) as it
    reports progress. Raises VideoProcessingError on failure. When
    stop_event (a threading.Event) is set, ffmpeg is ended at once and
    VideoStopped is raised; the caller removes the half-written file.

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
    stopped = []

    def _watch_stop():
        while proc.poll() is None:
            if stop_event.wait(0.1):
                if proc.poll() is None:
                    stopped.append(True)
                    proc.kill()
                return

    with proc:
        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()
        if stop_event is not None:
            threading.Thread(target=_watch_stop, daemon=True).start()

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
    if stopped or (stop_event is not None and stop_event.is_set() and proc.returncode != 0):
        raise VideoStopped("Stopped.")
    if proc.returncode != 0:
        raise VideoProcessingError(f"ffmpeg failed:\n{stderr_output[-2000:]}")
    if on_progress:
        on_progress(100.0)


# --- Target size: a video made to stay UNDER a size in MB -----------------
#
# Two passes of x264, so the size asked for is met closely. The bitrate
# comes from the size and the length. The sound gets less when the size
# is small. The picture size and the pictures a second are stepped down
# until each pixel gets enough bits, so the picture stays readable. After
# the work the file is measured; if it is over, it is done once more,
# lower.

SIZE_CHOICES_MB = (3, 6, 10, 25)
# The number picked is the size of the new file, in MB as Windows
# Explorer shows them.
_FILE_MB = 1024 * 1024             # MB as Windows Explorer shows it
MIN_WATCHABLE_VIDEO_KBPS = 100     # below this the picture is too poor to watch
_FIT_SAFETY = 0.96                 # room for the file's own tables
_MIN_BITS_PER_PIXEL = 0.018
# (short edge in pixels or None for "as the original", most pictures a second)
_FIT_LADDER = [(None, 30), (1080, 30), (720, 30), (720, 15), (480, 15), (360, 15), (240, 12)]


def _round_down_mb(mb: float) -> str:
    """"2" for 2.047, "6.8" for 6.82: never rounded up, so the number
    said is safe to use. Very small sizes keep two digits."""
    if mb >= 0.1:
        return f"{math.floor(mb * 10) / 10:g}"
    if mb <= 0:
        return "0"
    step = 10 ** (math.floor(math.log10(mb)) - 1)
    return f"{math.floor(mb / step) * step:.2g}"


def _fit_audio(total_kbps: float) -> tuple[int, int]:
    """(sound kbit/s, channels) for a total bitrate."""
    if total_kbps >= 1200:
        return 96, 2
    if total_kbps >= 500:
        return 64, 2
    if total_kbps >= 250:
        return 48, 1
    return 32, 1


def _even(n: float) -> int:
    return max(2, int(round(n / 2)) * 2)


def plan_fit(target_mb: float, duration_s: float, has_audio: bool, width: int, height: int,
             fps: float = 30.0) -> dict:
    """Works out how to make a video of this length and picture size fit
    under target_mb. Returns video_kbps, audio_kbps, audio_channels,
    width, height, fps (None = left as it is), out_fps, too_long."""
    duration_s = max(0.1, duration_s)
    fps = fps if fps and fps > 0 else 30.0
    total_kbps = target_mb * 1024 * 1024 * 8 * _FIT_SAFETY / duration_s / 1000
    audio_kbps, channels = _fit_audio(total_kbps) if has_audio else (0, 0)
    if has_audio and total_kbps < 110:
        audio_kbps = max(8, min(32, int(total_kbps * 0.3)))  # far too long: the sound gives way too
    video_kbps = int(total_kbps - audio_kbps)
    too_long = video_kbps < MIN_WATCHABLE_VIDEO_KBPS
    video_kbps = max(10, video_kbps)

    short = min(width, height)
    chosen = None
    for edge, max_fps in _FIT_LADDER:
        if edge is not None and edge >= short:
            continue  # never make the picture bigger
        scale = 1.0 if edge is None else edge / short
        out_w, out_h = (width, height) if edge is None else (_even(width * scale), _even(height * scale))
        out_fps = min(fps, max_fps)
        chosen = (out_w, out_h, out_fps)
        if video_kbps * 1000 / (out_w * out_h * out_fps) >= _MIN_BITS_PER_PIXEL:
            break
    out_w, out_h, out_fps = chosen
    return {
        "video_kbps": video_kbps, "audio_kbps": audio_kbps, "audio_channels": channels,
        "width": out_w, "height": out_h,
        "fps": None if out_fps >= fps - 0.5 else out_fps, "out_fps": out_fps,
        "too_long": too_long,
    }


def describe_plan(plan: dict) -> str:
    """"1280 x 720, 15 pictures a second" for the status line."""
    return f"{plan['width']} x {plan['height']}, {plan['out_fps']:.0f} pictures a second"


def _length_words(duration_s: float) -> str:
    minutes, seconds = divmod(int(round(duration_s)), 60)
    if minutes and seconds:
        return f"{minutes} min {seconds} s"
    return f"{minutes} min" if minutes else f"{seconds} s"


def too_long_message(limit_mb: float, duration_s: float, has_audio: bool, width: int, height: int,
                     file_bytes: int = 0) -> str:
    """What to tell the user BEFORE the work when the video is too long
    for a file of limit_mb: the size that works, and how many parts
    Split Video would make."""
    file_mb = limit_mb
    need_kbps = MIN_WATCHABLE_VIDEO_KBPS + (32 if has_audio else 0)
    need_file_bytes = need_kbps * 1000 * duration_s / 8 / _FIT_SAFETY
    needed_limit = max(math.ceil(limit_mb + 0.001),
                       math.ceil(need_file_bytes / _FILE_MB))
    part_mb = float(_round_down_mb(file_mb))
    if file_bytes > 0:  # as Split Video reckons: with the size of the file
        parts = max(2, math.ceil(file_bytes / (part_mb * _FILE_MB * SPLIT_SIZE_ROOM)))
    else:
        parts = len(compute_size_based_split(duration_s, part_mb, has_audio,
                                             reasonable_default_kbps(width, height)))
    return (
        f"This video is {_length_words(duration_s)} long. At {part_mb:g} MB "
        f"the picture would be too poor to watch.\n\n"
        f"What works:\n"
        f"  {needed_limit} MB or more, or\n"
        f"  Trim it shorter, or\n"
        f"  Split Video: {parts} parts of about {part_mb:g} MB each.\n\n"
        f"Resize to {limit_mb:g} MB anyway?"
    )


def build_fit_commands(ffmpeg_path: str, input_path: str, output_path: str, plan: dict, passlog: str,
                       crop_box: CropBox | None = None, trim_start: float = 0.0,
                       trim_duration: float | None = None, creation_time: str | None = None,
                       hdr: Hdr | None = None) -> tuple[list[str], list[str]]:
    """The two ffmpeg commands (first pass, second pass) for a plan of plan_fit."""
    filters = []
    if crop_box and not crop_box.is_degenerate():
        filters.append(f"crop={crop_box.width}:{crop_box.height}:{crop_box.left}:{crop_box.top}")
    if plan.get("fps"):
        filters.append(f"fps={plan['fps']:g}")
    filters.append(f"scale={plan['width']}:{plan['height']}:flags=lanczos")
    if hdr:
        filters += hdr_filters(hdr)

    common = [ffmpeg_path, "-y"]
    if trim_start > 0:
        common += ["-ss", f"{trim_start:.3f}"]
    common += ["-i", input_path]
    if trim_duration is not None:
        common += ["-t", f"{trim_duration:.3f}"]
    common += ["-vf", ",".join(filters), "-c:v", "libx264", "-preset", "medium",
               "-b:v", f"{plan['video_kbps']}k", "-pix_fmt", "yuv420p", "-passlogfile:v", passlog]
    if hdr:
        common += _NORMAL_COLOUR_MARKS
    # ":v": the pass belongs to the picture only. Without it newer ffmpeg
    # looks for a pass file of the sound too and stops.
    first = common + ["-pass:v", "1", "-an", "-f", "null", os.devnull]
    second = common + ["-pass:v", "2"]
    if plan.get("audio_kbps"):
        second += ["-c:a", "aac", "-b:a", f"{plan['audio_kbps']}k", "-ac", str(plan["audio_channels"])]
    else:
        second += ["-an"]
    second += _metadata_args(creation_time)
    second += ["-movflags", "+faststart", output_path]
    return first, second


def fit_video(ffmpeg_path: str, input_path: str, output_path: str, plan: dict, target_mb: float,
              duration_s: float, on_progress=None, crop_box: CropBox | None = None,
              trim_start: float = 0.0, trim_duration: float | None = None,
              creation_time: str | None = None, stop_event=None, hdr: Hdr | None = None) -> dict:
    """Encodes to output_path with two passes and measures the result.
    The new file keeps the filming date (creation_time) and no other tag
    of the original, so no GPS position. With `hdr` the picture is turned
    into normal colours.
    A file over target_mb is done once more with a lower bitrate.
    on_progress(percent, again) - again is True in the second run.
    Returns size_bytes, under (True when at or under the size), runs,
    video_kbps (of the last run)."""
    target_bytes = target_mb * 1024 * 1024
    video_kbps = plan["video_kbps"]
    work_dir = tempfile.mkdtemp(prefix="carmen-resizer-pass-")
    try:
        for run in (1, 2):
            again = run == 2
            first, second = build_fit_commands(
                ffmpeg_path, input_path, output_path, dict(plan, video_kbps=video_kbps),
                os.path.join(work_dir, "pass"), crop_box, trim_start, trim_duration, creation_time, hdr)

            def half(offset, again=again):
                if on_progress is None:
                    return None
                return lambda pct: on_progress(offset + pct / 2, again)

            run_ffmpeg_with_progress(first, duration_s, on_progress=half(0), stop_event=stop_event)
            run_ffmpeg_with_progress(second, duration_s, on_progress=half(50), stop_event=stop_event)
            size = os.path.getsize(output_path)
            get_logger().info("Fit run %d: asked %.2f MB, got %d bytes at %d kbit/s video",
                              run, target_mb, size, video_kbps)
            if size <= target_bytes or again:
                break
            # Over: take the surplus (and half as much again) off the video bitrate.
            surplus_kbps = (size - target_bytes) * 8 / max(0.1, duration_s) / 1000
            video_kbps = max(8, int(video_kbps - surplus_kbps * 1.5 - 2))
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return {"size_bytes": size, "under": size <= target_bytes, "runs": run, "video_kbps": video_kbps}
