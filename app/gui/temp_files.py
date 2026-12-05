"""
Session-wide registry of temp files created for preview-frame extraction
(trim scrubbing, initial thumbnails, etc). Each call site already removes
its own temp file immediately after use in a `finally` block -- this
registry is a safety net so that if the app is closed mid-operation (or a
future code path forgets the cleanup), a final sweep on exit still removes
anything left behind instead of it lingering in the OS temp folder.
"""
import os

_registered: set[str] = set()


def register(path: str) -> None:
    _registered.add(path)


def unregister(path: str) -> None:
    _registered.discard(path)


def cleanup_all() -> None:
    for path in list(_registered):
        try:
            os.remove(path)
        except OSError:
            pass
        _registered.discard(path)
