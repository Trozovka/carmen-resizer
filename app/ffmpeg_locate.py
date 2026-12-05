"""
Finds the ffmpeg/ffprobe binaries to use.

In the packaged Windows .exe, ffmpeg.exe/ffprobe.exe are bundled directly
inside the PyInstaller onefile bundle and extracted next to the running
app at startup (sys._MEIPASS). In development (this repo, on Linux/WSL),
a static Linux ffmpeg/ffprobe pair lives in .devtools/bin/ and is used
instead so the app can actually be run and tested without Windows.
"""
import os
import shutil
import sys
from pathlib import Path


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _bundled_dir() -> Path:
    if getattr(sys, "frozen", False):
        # PyInstaller onefile extracts bundled binaries here at runtime.
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return _project_root()


def _find(binary_name_nt: str, binary_name_posix: str) -> str:
    exe_name = binary_name_nt if os.name == "nt" else binary_name_posix

    bundled = _bundled_dir() / exe_name
    if bundled.is_file():
        return str(bundled)

    devtools = _project_root() / ".devtools" / "bin" / exe_name
    if devtools.is_file():
        return str(devtools)

    on_path = shutil.which(exe_name)
    if on_path:
        return on_path

    raise FileNotFoundError(
        f"Could not find {exe_name}. Expected it bundled with the app, in "
        f".devtools/bin/, or on PATH."
    )


def get_ffmpeg_path() -> str:
    return _find("ffmpeg.exe", "ffmpeg")


def get_ffprobe_path() -> str:
    return _find("ffprobe.exe", "ffprobe")
