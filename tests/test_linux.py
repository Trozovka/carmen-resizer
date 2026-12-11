"""The Linux program: computer ID, update entry, fonts and icon."""
import hashlib
import sys
from unittest.mock import MagicMock

import pytest

from app import license as license_mod, update_check


def _manifest(data):
    response = MagicMock()
    response.json.return_value = data
    response.raise_for_status.return_value = None
    return response


def test_linux_fingerprint_is_sha256_of_machine_id(monkeypatch):
    monkeypatch.setattr(license_mod.os, "name", "posix")
    monkeypatch.setattr(license_mod, "_linux_machine_id", lambda: "0123456789abcdef0123456789abcdef")
    fp = license_mod.get_machine_fingerprint()
    assert fp == hashlib.sha256(b"0123456789abcdef0123456789abcdef").hexdigest()
    assert len(fp) == 64 and fp == fp.lower()


def test_machine_id_read_from_file(monkeypatch, tmp_path):
    monkeypatch.setattr(license_mod.sys, "platform", "linux")
    real_path = license_mod.Path
    fake = tmp_path / "machine-id"
    fake.write_text("abcdef0123456789abcdef0123456789\n")
    monkeypatch.setattr(license_mod, "Path", lambda name: fake if name == "/etc/machine-id" else real_path(name))
    assert license_mod._linux_machine_id() == "abcdef0123456789abcdef0123456789"


def test_no_machine_id_outside_linux(monkeypatch):
    monkeypatch.setattr(license_mod.sys, "platform", "win32")
    assert license_mod._linux_machine_id() is None


def test_licence_platform_stays_windows():
    # The licence server knows the seat pools "windows" (desktop) and "web".
    assert license_mod.SHOP_PLATFORM == "windows"


def test_linux_reads_only_its_own_entry(monkeypatch):
    monkeypatch.setattr(update_check, "LINUX", True)
    data = {"carmen-resizer": {"version": "99.0.0", "url": "https://example.org/windows"},
            "carmen-resizer-linux": {"version": "98.0.0", "url": "https://example.org/linux"}}
    monkeypatch.setattr(update_check.requests, "get", lambda *a, **k: _manifest(data))
    result = update_check.check_for_update()
    assert result["status"] == "update_available" and result["url"] == "https://example.org/linux"


def test_linux_without_own_entry_never_points_to_windows(monkeypatch):
    monkeypatch.setattr(update_check, "LINUX", True)
    data = {"carmen-resizer": {"version": "99.0.0", "url": "https://example.org/windows"}}
    monkeypatch.setattr(update_check.requests, "get", lambda *a, **k: _manifest(data))
    result = update_check.check_for_update()
    assert result["status"] == "up_to_date" and "windows" not in str(result)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="fontconfig is a Linux part")
def test_linux_fonts_load_through_fontconfig(monkeypatch):
    from app.gui import theme
    monkeypatch.setattr(theme, "FONT", theme._FALLBACK)
    monkeypatch.setattr(theme, "FONT_BOLD", theme._FALLBACK)
    assert theme.load_fonts() is True
    assert theme.FONT == "IBM Plex Sans"


def test_linux_icon_picture_from_ico():
    tk = pytest.importorskip("tkinter")
    from app.gui import theme
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no screen")
    try:
        photo = theme.linux_icon_photo(root)
        assert photo is not None and photo.width() == 256
    finally:
        root.destroy()
