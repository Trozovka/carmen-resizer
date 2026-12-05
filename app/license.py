"""
Gumroad license activation and device lock.

How it works (see README for the full writeup of what this does and
doesn't protect against):
  - First launch: user enters their license key, we call Gumroad's
    license verify API ONCE, with increment_uses_count=true.
  - Gumroad's returned "uses" counts every activation of this key so
    far, including this one. Up to MAX_ACTIVATIONS is allowed (covers
    a reinstall or a new PC); above that -> refuse, tell the user plainly.
  - Refunded, chargebacked or disputed purchases are refused.
  - Every later launch: if the local record exists and matches this
    machine's fingerprint, the app opens with NO Gumroad call at all
    (works fully offline). Only activate() talks to Gumroad, and it is
    only reached from the activation screen.
"""
import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

import requests

GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"

# Filled in once the Gumroad product exists — see README "Gumroad setup".
GUMROAD_PRODUCT_ID = "zHHJZ56r4N6wLslX3njyKQ=="

# Highest Gumroad "uses" count still accepted. Every activation counts,
# including a reinstall on the same PC.
MAX_ACTIVATIONS = 5

# The online check may never hold the window. Each wait is limited, and
# the whole call is cut off after NET_HARD_TIMEOUT_S whatever happens.
NET_CONNECT_TIMEOUT_S = 8
NET_READ_TIMEOUT_S = 12
NET_HARD_TIMEOUT_S = 20

APP_DATA_FOLDER_NAME = "SimplePhotoVideoResizer"
ACTIVATION_FILENAME = "activation.json"

# Free and Pro in one program. Free for good: one photo or one video at a
# time. Pro: many files in one go, and Split Video. Every new install
# gets all of Pro for TRIAL_DAYS, counted from the first start.
TRIAL_DAYS = 30
TRIAL_FILENAME = "trial.json"
BUY_URL = "https://trozovka.gumroad.com/l/simple-photo-video-resizer"
PRO_PRICE_TEXT = "USD 10, one payment"


class LicenseError(Exception):
    """User-facing licensing failure — message is safe to show as-is."""


def app_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", str(Path.home())))
    else:
        base = Path.home() / ".config"
    d = base / APP_DATA_FOLDER_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _activation_file() -> Path:
    return app_data_dir() / ACTIVATION_FILENAME


def get_machine_fingerprint() -> str:
    """
    Derived from the Windows install's MachineGuid, readable from the
    registry without admin rights. On non-Windows platforms (this app
    only ships for Windows) falls back to a MAC-address-derived value,
    purely so this module can be exercised during development.
    """
    if os.name == "nt":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            )
            raw, _ = winreg.QueryValueEx(key, "MachineGuid")
            winreg.CloseKey(key)
        except OSError:
            raw = f"fallback-{uuid.getnode()}"
    else:
        raw = f"dev-fallback-{uuid.getnode()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load_activation() -> dict | None:
    f = _activation_file()
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_activation(license_key: str, fingerprint: str) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    _activation_file().write_text(json.dumps(data), encoding="utf-8")


def has_valid_local_activation() -> bool:
    """True if this machine already has a matching activation record —
    no internet needed. This is what makes every launch after the first
    work fully offline."""
    record = _load_activation()
    if not record:
        return False
    return record.get("fingerprint") == get_machine_fingerprint()


def _post_with_deadline(url: str, data: dict):
    """requests.post with a hard limit on the whole call. The timeout of
    requests itself only limits each single wait (connect, one read); a
    dead or very slow network could still hold the call much longer.
    The request runs on a helper thread; when the limit passes, this
    raises TimeoutError and the helper is left to die on its own."""
    box: dict = {}

    def _call():
        try:
            box["resp"] = requests.post(url, data=data, timeout=(NET_CONNECT_TIMEOUT_S, NET_READ_TIMEOUT_S))
        except BaseException as e:  # handed to the caller below
            box["error"] = e

    t = threading.Thread(target=_call, daemon=True)
    t.start()
    t.join(NET_HARD_TIMEOUT_S)
    if "error" in box:
        raise box["error"]
    if "resp" not in box:
        raise TimeoutError(f"No answer within {NET_HARD_TIMEOUT_S:g} seconds")
    return box["resp"]


def verify_license_online(license_key: str) -> dict:
    license_key = (license_key or "").strip()
    if not license_key:
        raise LicenseError("Please enter your license key.")

    try:
        resp = _post_with_deadline(
            GUMROAD_VERIFY_URL,
            {
                "product_id": GUMROAD_PRODUCT_ID,
                "license_key": license_key,
                "increment_uses_count": "true",
            },
        )
    except (requests.RequestException, TimeoutError) as e:
        raise LicenseError(
            "Could not reach Gumroad to verify your license. Check your internet "
            "connection and try again."
        ) from e

    try:
        data = resp.json()
    except ValueError as e:
        raise LicenseError("Unexpected response from Gumroad. Please try again.") from e

    if not data.get("success"):
        raise LicenseError(data.get("message") or "That license key isn't valid. Please check it and try again.")

    return data


def activate(license_key: str) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure.
    """
    license_key = (license_key or "").strip()
    data = verify_license_online(license_key)

    purchase = data.get("purchase") or {}
    if purchase.get("refunded") or purchase.get("chargebacked") or purchase.get("disputed"):
        raise LicenseError(
            "This purchase was refunded or disputed, so its license key can't "
            "be activated."
        )

    uses = data.get("uses", 1)
    if uses is not None and uses > MAX_ACTIVATIONS:
        raise LicenseError(
            f"This license has already been activated {MAX_ACTIVATIONS} times, "
            "which is the limit. Buy another license on Gumroad, or contact "
            "support if you replaced your PC."
        )

    _save_activation(license_key, get_machine_fingerprint())


def ensure_licensed() -> bool:
    """True if the app can proceed straight into the main window with no
    license prompt (valid local activation already on file)."""
    return has_valid_local_activation()


# --- Free / trial / Pro ---------------------------------------------------

def _trial_file() -> Path:
    return app_data_dir() / TRIAL_FILENAME


def trial_days_left(now: float | None = None) -> int:
    """Days of the free Pro trial still left on this computer. The first
    call writes the start date. A file that cannot be read or written
    counts as a trial that is over: the free tools still work."""
    now = time.time() if now is None else now
    f = _trial_file()
    started = None
    if f.is_file():
        try:
            started = float(json.loads(f.read_text(encoding="utf-8"))["started"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
    if started is None:
        try:
            f.write_text(json.dumps({"started": now}), encoding="utf-8")
        except OSError:
            return 0
        started = now
    if started > now:  # clock was set back
        return 0
    used_days = int((now - started) // 86400)
    return max(0, TRIAL_DAYS - used_days)


def status(now: float | None = None) -> dict:
    """{"plan": "pro" | "trial" | "free", "trial_days_left": int}.
    Never raises and never needs internet."""
    try:
        if has_valid_local_activation():
            return {"plan": "pro", "trial_days_left": 0}
        days = trial_days_left(now)
    except Exception:
        return {"plan": "free", "trial_days_left": 0}
    return {"plan": "trial" if days > 0 else "free", "trial_days_left": days}


def pro_allowed(now: float | None = None) -> bool:
    return status(now)["plan"] in ("pro", "trial")


def plan_line(st: dict | None = None) -> str:
    st = st or status()
    if st["plan"] == "pro":
        return "Pro is active on this computer"
    if st["plan"] == "trial":
        d = st["trial_days_left"]
        return f"Free trial of Pro: {d} day{'' if d == 1 else 's'} left"
    return "Free version"
