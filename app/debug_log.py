"""
Lightweight debug log for sanity-checking encode commands (target
bitrate, maxrate/bufsize, trim/crop filters actually sent to ffmpeg).
Written to the same per-user app data folder as the license activation
record, so it's somewhere a real install can be inspected without
needing a console.
"""
import logging

from app.license import app_data_dir

_logger: logging.Logger | None = None


def get_logger() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger

    logger = logging.getLogger("simple_photo_video_resizer")
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(app_data_dir() / "debug.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False

    _logger = logger
    return logger
