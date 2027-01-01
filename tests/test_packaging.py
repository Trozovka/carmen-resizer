"""Every build recipe packs the data files the program opens, and leaves
NumPy out. A data file missing from a recipe shows only on the user's
computer (the tab that needs it fails), so it is caught here."""
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# The Linux build script lives outside this repository (author's computer).
LINUX_SCRIPT = Path(os.environ.get("CARMEN_LINUX_BUILD_SCRIPT",
                                   Path.home() / "carmen-linux" / "build" / "build-resizer.sh"))

RECIPES = {
    "workflow": ROOT / ".github" / "workflows" / "build.yml",
    "README": ROOT / "README.md",
    "Linux script": LINUX_SCRIPT,
}


def _data_files_the_program_opens() -> set[str]:
    """Single files under assets/ named in the program's own code."""
    names = set()
    for source in (ROOT / "app").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        for name in re.findall(r'"([\w-]+\.(?:json|ico))"', text):
            if (ROOT / "assets" / name).is_file():
                names.add(name)
    return names


def test_the_program_opens_the_files_this_test_knows():
    assert {"passport_documents.json", "carmen.ico"} <= _data_files_the_program_opens()


@pytest.mark.parametrize("recipe", RECIPES)
def test_recipe_packs_every_data_file_and_leaves_numpy_out(recipe):
    path = RECIPES[recipe]
    if not path.is_file():
        pytest.skip(f"{path} is not on this computer")
    text = path.read_text(encoding="utf-8")
    add_data = " ".join(re.findall(r'--add-data\s+"([^"]+)"', text))
    for name in sorted(_data_files_the_program_opens()):
        assert name in add_data, f"{recipe}: no --add-data for assets/{name}"
    assert "fonts" in add_data and "logo" in add_data
    assert "--collect-all tkinterdnd2" in text
    assert "--exclude-module numpy" in text
    assert "opencv-python" not in text.lower() and "import cv2" not in text  # nothing installs or loads it


@pytest.mark.parametrize("recipe", ["workflow", "Linux script"])
def test_recipe_checks_the_built_folder(recipe):
    path = RECIPES[recipe]
    if not path.is_file():
        pytest.skip(f"{path} is not on this computer")
    assert "check_package.py" in path.read_text(encoding="utf-8")


def test_package_check_finds_a_missing_file_and_an_unwanted_part(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_package", ROOT / "tools" / "check_package.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    inner = tmp_path / "_internal"
    for name in check.NEEDED:
        (inner / name).mkdir(parents=True)
    assert check.problems(tmp_path) == []
    (inner / "assets" / "passport_documents.json").rmdir()
    (inner / "numpy").mkdir()
    assert check.problems(tmp_path) == ["missing: assets/passport_documents.json", "must not be inside: numpy"]


def test_tcl_time_zone_files_stay_out_because_nothing_asks_for_a_zone():
    """Tcl reads tzdata only for `clock format`, `scan` and `add`. The
    Tcl scripts the program loads (Tk, tkdnd) use none of them, and the
    program itself takes dates from Python."""
    import tkinter
    import tkinterdnd2
    iss = (ROOT / "installer.iss").read_text(encoding="utf-8")
    assert r"\_internal\_tcl_data\tzdata" in iss
    tcl = tkinter.Tcl()
    tk_dir = Path(tcl.eval("info library")).parent / f"tk{tcl.eval('info tclversion')}"
    scripts = [*tk_dir.rglob("*.tcl"), *Path(tkinterdnd2.__file__).parent.rglob("*.tcl")]
    assert scripts
    asks = re.compile(r"\bclock\s+(format|scan|add)\b")
    assert [str(p) for p in scripts if asks.search(p.read_text(encoding="utf-8", errors="replace"))] == []
    assert [str(p) for p in (ROOT / "app").rglob("*.py")
            if asks.search(p.read_text(encoding="utf-8")) or "tkcalendar" in p.read_text(encoding="utf-8")] == []
