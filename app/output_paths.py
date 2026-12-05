"""
Automatic output-location logic: every processed file gets a sibling
subfolder created next to its ORIGINAL file's own location (not a
single shared folder picked once), so a batch spanning multiple source
folders fans back out correctly.

Each new run OVERWRITES that source file's own previous output rather
than accumulating numbered copies -- an earlier version appended a
numeric suffix on collision instead, which silently left old files
behind on every re-run and made folder totals (and, for Split, the
"how many files did we just make" count) drift upward over time.
"""
from pathlib import Path

PHOTO_OUTPUT_SUBFOLDER = "resized photo"
VIDEO_REDUCE_OUTPUT_SUBFOLDER = "resized video"
VIDEO_SPLIT_OUTPUT_SUBFOLDER = "split video"


def get_output_dir(original_file_path: str, subfolder_name: str) -> Path:
    """Creates (if missing) and returns the subfolder living next to
    original_file_path. Never clears an existing folder's contents."""
    original = Path(original_file_path)
    out_dir = original.parent / subfolder_name
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def find_existing_output_dirs(source_paths: list[str], subfolder_name: str) -> list[Path]:
    """The unique output dirs implied by these source files' own
    locations, WITHOUT creating any that don't already exist -- used by
    the "Clear" button so it never conjures a folder into existence
    just to report it as empty."""
    seen: list[Path] = []
    for p in source_paths:
        d = Path(p).parent / subfolder_name
        if d.is_dir() and d not in seen:
            seen.append(d)
    return seen


def list_files_in_dirs(dirs: list[Path]) -> list[Path]:
    files: list[Path] = []
    for d in dirs:
        files.extend(sorted(f for f in d.iterdir() if f.is_file()))
    return files


def delete_files(files: list[Path]) -> int:
    """Best-effort delete; returns how many were actually removed."""
    deleted = 0
    for f in files:
        try:
            f.unlink()
            deleted += 1
        except OSError:
            pass
    return deleted
