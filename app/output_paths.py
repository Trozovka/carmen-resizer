"""
Where the new files go, and which files the app may remove again.

Every processed file gets a subfolder beside its ORIGINAL file (not one
shared folder), so a batch from several folders fans back out correctly.

Two rules:
  - Never overwrite. If the name is taken, the new file gets " (2)",
    " (3)" and so on (unique_path / reserve_output_path).
  - "Clear" removes only files this app wrote itself. Each written file
    is recorded (record_output) in a small list kept in the settings
    folder. Files of the user that happen to sit in the same folder are
    never touched. On Windows the files go to the Recycle Bin.
"""
import json
import os
import threading
from pathlib import Path

PHOTO_OUTPUT_SUBFOLDER = "resized photo"
VIDEO_REDUCE_OUTPUT_SUBFOLDER = "resized video"
VIDEO_SPLIT_OUTPUT_SUBFOLDER = "split video"

LEDGER_FILENAME = "written_files.json"
_LEDGER_MAX = 5000  # oldest entries are dropped beyond this

_lock = threading.Lock()


def get_output_dir(original_file_path: str, subfolder_name: str) -> Path:
    """Creates (if missing) and returns the subfolder living next to
    original_file_path. Never clears an existing folder's contents."""
    original = Path(original_file_path)
    out_dir = original.parent / subfolder_name
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def find_existing_output_dirs(source_paths: list[str], subfolder_name: str) -> list[Path]:
    """The unique output dirs implied by these source files' own
    locations, WITHOUT creating any that don't already exist."""
    seen: list[Path] = []
    for p in source_paths:
        d = Path(p).parent / subfolder_name
        if d.is_dir() and d not in seen:
            seen.append(d)
    return seen


# --- never overwrite ------------------------------------------------------

def unique_path(path: Path, also_taken=()) -> Path:
    """`path` itself when that name is free, otherwise "name (2).ext",
    "name (3).ext" ... `also_taken` holds names already promised to
    other files of the same run that are not on disk yet."""
    path = Path(path)
    taken = {_key(p) for p in also_taken}
    candidate = path
    n = 2
    while candidate.exists() or _key(candidate) in taken:
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def reserve_output_path(out_dir: Path, stem: str, suffix: str) -> Path:
    """A free name in out_dir, claimed at once by creating an empty file,
    so two files of one run can never get the same name (photo.png and
    photo.jpg both want photo.jpg)."""
    out_dir = Path(out_dir)
    n = 1
    while True:
        name = f"{stem}{suffix}" if n == 1 else f"{stem} ({n}){suffix}"
        candidate = out_dir / name
        try:
            with open(candidate, "x"):
                pass
            return candidate
        except FileExistsError:
            n += 1


def unique_group_stem(out_dir: Path, stem: str, names_for_stem) -> str:
    """For a set of files that belong together (the parts of one split):
    the first of "stem", "stem (2)", "stem (3)" ... for which none of
    the names from names_for_stem(stem) exists in out_dir."""
    out_dir = Path(out_dir)
    n = 1
    while True:
        candidate = stem if n == 1 else f"{stem} ({n})"
        if not any((out_dir / name).exists() for name in names_for_stem(candidate)):
            return candidate
        n += 1


# --- the list of files this app wrote -------------------------------------

def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _ledger_file() -> Path:
    from app import license as license_mod  # late: tests point app_data_dir at a temp folder
    return license_mod.app_data_dir() / LEDGER_FILENAME


def _stamp(path) -> list | None:
    """[size, time last written] of a file, or None when it is gone."""
    try:
        st = os.stat(path)
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def _read_ledger() -> dict[str, dict]:
    """{key: {"path": ..., "stamp": [size, mtime]}} in the order written."""
    try:
        data = json.loads(_ledger_file().read_text(encoding="utf-8"))
        return {_key(e["path"]): {"path": str(e["path"]), "stamp": list(e["stamp"])}
                for e in data if isinstance(e, dict) and "path" in e and "stamp" in e}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def _write_ledger(entries: dict[str, dict]) -> None:
    try:
        f = _ledger_file()
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(entries.values())[-_LEDGER_MAX:]), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass  # the list is a convenience; the work itself must not fail on it


def record_output(path) -> None:
    """Notes that the app wrote this file, with its size and time, so a
    file the user later puts under the same name is not taken for ours.
    Safe from any thread."""
    stamp = _stamp(path)
    if stamp is None:
        return
    with _lock:
        entries = _read_ledger()
        entries.pop(_key(path), None)
        entries[_key(path)] = {"path": os.path.abspath(str(path)), "stamp": stamp}
        _write_ledger(entries)


def forget_outputs(paths) -> None:
    gone = {_key(p) for p in paths}
    with _lock:
        entries = _read_ledger()
        _write_ledger({k: e for k, e in entries.items() if k not in gone})


def is_own_file(path) -> bool:
    """True when the app wrote this file and it was not changed since."""
    entry = _read_ledger().get(_key(path))
    return entry is not None and _stamp(path) == entry["stamp"]


def own_files_in_dirs(dirs: list[Path]) -> list[Path]:
    """Files in these folders that this app wrote, that still exist and
    were not changed since. Entries whose file is gone or changed are
    dropped from the list on the way."""
    wanted = {_key(d) for d in dirs}
    with _lock:
        entries = _read_ledger()
        alive = {k: e for k, e in entries.items() if _stamp(e["path"]) == e["stamp"]}
        if len(alive) != len(entries):
            _write_ledger(alive)
    return sorted(Path(e["path"]) for e in alive.values() if _key(Path(e["path"]).parent) in wanted)


def count_other_files(dirs: list[Path], own: list[Path]) -> int:
    """How many files in these folders are NOT ours (they stay)."""
    own_keys = {_key(p) for p in own}
    n = 0
    for d in dirs:
        try:
            n += sum(1 for f in d.iterdir() if f.is_file() and _key(f) not in own_keys)
        except OSError:
            pass
    return n


# --- removing ---------------------------------------------------------------

def recycle_bin_available() -> bool:
    return os.name == "nt"


def _send_to_recycle_bin(files: list[Path]) -> bool:
    """Windows only: moves the files to the Recycle Bin in one silent
    shell operation. True when Windows reports success."""
    if os.name != "nt" or not files:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", wintypes.LPVOID),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 0x0003
        FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x0004, 0x0010, 0x0040, 0x0400
        # Full paths, each ended by NUL, the whole list ended by one more NUL.
        joined = "\0".join(os.path.abspath(str(f)) for f in files) + "\0\0"
        buf = ctypes.create_unicode_buffer(joined, len(joined))
        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = ctypes.cast(buf, wintypes.LPCWSTR)
        op.pTo = None
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        shell32 = ctypes.windll.shell32
        shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
        shell32.SHFileOperationW.restype = ctypes.c_int
        result = shell32.SHFileOperationW(ctypes.byref(op))
        return result == 0 and not op.fAnyOperationsAborted
    except Exception:
        return False


def remove_own_files(files: list[Path]) -> tuple[int, bool]:
    """Removes files this app wrote: to the Recycle Bin on Windows,
    otherwise deleted. Returns (how many are gone, went_to_recycle_bin).
    A file that is not in the app's own list is refused, whatever the
    caller passes."""
    files = [Path(f) for f in files if is_own_file(f)]
    if not files:
        return 0, False
    recycled = _send_to_recycle_bin(files)
    if not recycled:
        for f in files:
            try:
                f.unlink()
            except OSError:
                pass
    gone = [f for f in files if not f.exists()]
    forget_outputs(gone)
    return len(gone), recycled


def clear_question(count: int, folder_desc: str, other_count: int) -> str:
    """The exact text of the Clear question."""
    files = "1 file" if count == 1 else f"{count} files"
    them, they_are = ("it", "It is") if count == 1 else ("them", "They are")
    if recycle_bin_available():
        text = (f"Move {files} that this app made in {folder_desc} to the Recycle Bin?\n\n"
                f"You can get {them} back from the Recycle Bin.")
    else:
        text = f"Remove {files} that this app made in {folder_desc}?\n\n{they_are} deleted for good."
    text += "\n\nYour original files are not touched."
    if other_count:
        others = "1 other file" if other_count == 1 else f"{other_count} other files"
        text += f" {others} in the folder will stay."
    return text
