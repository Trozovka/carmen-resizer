"""Checks a built program folder (PyInstaller --onedir) before it is packed.

    python tools/check_package.py dist/CarmenResizer

Fails (exit 1) when a data file the program opens is missing from the
folder, or when a part that must stay out (OpenCV, NumPy) is inside.
Run by the Windows workflow and by the Linux build script.
"""
import sys
from pathlib import Path

# Files the program opens at run time, as paths inside "_internal".
NEEDED = [
    "assets/passport_documents.json",
    "assets/carmen.ico",
    "assets/fonts",
    "assets/logo",
    "tkinterdnd2/tkdnd",
]
# Not used by the program; about 130 MB when they slip in.
UNWANTED = ["cv2", "numpy", "numpy.libs"]


def problems(folder: Path) -> list[str]:
    inner = folder / "_internal"
    found = [f"missing: {name}" for name in NEEDED if not (inner / name).exists()]
    found += [f"must not be inside: {name}" for name in UNWANTED if (inner / name).exists()]
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    bad = problems(Path(sys.argv[1]))
    for line in bad:
        print(line)
    print("package check:", "FAILED" if bad else "ok")
    sys.exit(1 if bad else 0)
