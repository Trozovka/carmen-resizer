"""
Licence activation and device lock.

Two kinds of Pro key:
  - Keys from the captainmunar.com shop (CR-XXXXX-XXXXX-XXXXX-XXXXX).
    They are checked by the licence server (see app/licence_server.py):
    the server answers with a signed licence (a token) for this computer,
    two computers per key. Every start checks the token offline. When it
    is 30 days old or more it is renewed quietly in the background; a
    refunded purchase or a released computer switches Pro off.
  - Older keys bought on Gumroad before the shop opened. They still
    activate the old way, described below.

The older Gumroad keys (see README for what this does and doesn't
protect against):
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
import shutil
import threading
import time
import uuid
from pathlib import Path

import requests

from app import licence_server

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

APP_DATA_FOLDER_NAME = "CarmenResizer"
# The folder of versions up to 1.2.0 (Simple Photo & Video Resizer). Its
# files are copied once into the new folder; the old folder is left as it is.
OLD_APP_DATA_FOLDER_NAME = "SimplePhotoVideoResizer"
ACTIVATION_FILENAME = "activation.json"
# Licence activation, trial date, settings, and the list of files the app wrote.
CARRIED_OVER_FILES = (ACTIVATION_FILENAME, "trial.json", "settings.json", "written_files.json")
CARRY_OVER_MARK = "carried-over.json"

# Free and Pro in one program. Free for good: one photo or one video at a
# time. Pro: many files in one go, and Split Video. Every new install
# gets all of Pro for TRIAL_DAYS, counted from the first start.
TRIAL_DAYS = 30
TRIAL_FILENAME = "trial.json"
BUY_URL = "https://captainmunar.com/carmen/#buy"
PRO_PRICE_TEXT = "USD 8, one payment"

# The licence server's name for this program, and the first two letters
# of its shop keys.
SHOP_PRODUCT = "carmenresizer"
SHOP_KEY_PREFIX = "CR"
SHOP_PLATFORM = "windows"

UNREACHABLE_MESSAGE = (
    "Could not reach the licence server to check your key. Check your "
    "internet connection and try again."
)


class LicenseError(Exception):
    """User-facing licensing failure — message is safe to show as-is."""


def _settings_base() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", str(Path.home())))
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


_carry_over_checked: set[str] = set()


def carry_over_old_settings(new_dir: Path, old_dir: Path) -> list[str]:
    """One-time copy of the licence activation, trial date and settings
    from the folder of the old name into the new folder. Returns the
    names copied. A file that is already in the new folder is never
    replaced. The old folder is only read. When all is done a small mark
    file is written, so the copy is never made again; if a copy fails,
    there is no mark and the next start tries again."""
    mark = new_dir / CARRY_OVER_MARK
    if mark.is_file():
        return []
    copied = []
    try:
        if old_dir.is_dir():
            for name in CARRIED_OVER_FILES:
                src, dst = old_dir / name, new_dir / name
                if src.is_file() and not dst.exists():
                    tmp = new_dir / (name + ".copying")
                    shutil.copy2(src, tmp)
                    os.replace(tmp, dst)
                    copied.append(name)
        mark.write_text(json.dumps({"from": OLD_APP_DATA_FOLDER_NAME, "copied": copied}), encoding="utf-8")
    except OSError:
        pass  # never stops the program; tried again on the next start
    return copied


def app_data_dir() -> Path:
    base = _settings_base()
    d = base / APP_DATA_FOLDER_NAME
    d.mkdir(parents=True, exist_ok=True)
    if str(d) not in _carry_over_checked:
        # Before anything reads or writes the trial date or the licence.
        carry_over_old_settings(d, base / OLD_APP_DATA_FOLDER_NAME)
        _carry_over_checked.add(str(d))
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


def _save_activation(license_key: str, fingerprint: str, token: str | None = None) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    if token:
        data["token"] = token
    f = _activation_file()
    tmp = f.with_name(f.name + ".saving")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, f)


def _remove_activation() -> None:
    try:
        _activation_file().unlink()
    except FileNotFoundError:
        pass


def _token_payload(token, now: float | None = None) -> dict | None:
    """The token's contents when it is good for this program on this
    computer and not past its end date, else None."""
    now = time.time() if now is None else now
    return licence_server.check_token(
        token, SHOP_PRODUCT, get_machine_fingerprint(), now,
        public_b64=licence_server.PUBLIC_KEY_B64,
    )


def has_valid_local_activation() -> bool:
    """True if this machine already has a matching activation record —
    no internet needed. This is what makes every launch after the first
    work fully offline. A shop key needs a good signed token for this
    computer; an older Gumroad record (no token) needs the matching
    fingerprint, as before."""
    record = _load_activation()
    if not record:
        return False
    if record.get("token"):
        return _token_payload(record.get("token")) is not None
    return record.get("fingerprint") == get_machine_fingerprint()


def _run_with_deadline(fn):
    """Runs fn() with a hard limit on the whole call. The timeout of
    requests itself only limits each single wait (connect, one read); a
    dead or very slow network could still hold the call much longer.
    The call runs on a helper thread; when the limit passes, this raises
    TimeoutError and the helper is left to die on its own."""
    box: dict = {}

    def _call():
        try:
            box["resp"] = fn()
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


def _post_with_deadline(url: str, data: dict):
    """requests.post (form data) with the hard limit above."""
    return _run_with_deadline(
        lambda: requests.post(url, data=data, timeout=(NET_CONNECT_TIMEOUT_S, NET_READ_TIMEOUT_S)))


def _shop_call(path: str, body: dict) -> tuple[int, dict]:
    """One call to the licence server with the same hard limit: (status
    code, answer). Raises requests.RequestException or TimeoutError when
    there is no answer. Tests replace this function."""
    return _run_with_deadline(
        lambda: licence_server.post(path, body, timeout=(NET_CONNECT_TIMEOUT_S, NET_READ_TIMEOUT_S)))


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
        raise LicenseError(UNREACHABLE_MESSAGE) from e

    try:
        data = resp.json()
    except ValueError as e:
        raise LicenseError("Unexpected answer from the licence server. Please try again.") from e

    if not data.get("success"):
        raise LicenseError(data.get("message") or "That license key isn't valid. Please check it and try again.")

    return data


def _activate_shop_key(license_key: str) -> None:
    fingerprint = get_machine_fingerprint()
    body = {"key": license_key, "mid": fingerprint, "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    try:
        code, data = _shop_call("/api/activate", body)
    except (requests.RequestException, TimeoutError, OSError) as e:
        raise LicenseError(UNREACHABLE_MESSAGE) from e
    token = data.get("token")
    if code == 200 and token and _token_payload(token) is not None:
        _save_activation(license_key, fingerprint, token)
        return
    message = str(data.get("message") or "").strip()
    if 400 <= code < 500 and message:
        # The server's sentences are written for the user already
        # ("This licence key is not valid for this product.", seats full).
        raise LicenseError(message[:300])
    raise LicenseError("Unexpected answer from the licence server. Please try again.")


def activate(license_key: str) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure.
    """
    license_key = (license_key or "").strip()
    if licence_server.looks_like_shop_key(license_key, SHOP_KEY_PREFIX):
        _activate_shop_key(license_key)
        return

    # An older key bought on Gumroad before the shop opened.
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
            "which is the limit. Buy another licence, or write to "
            "hello@captainmunar.com if you replaced your PC."
        )

    _save_activation(license_key, get_machine_fingerprint())


def renew_quietly(now: float | None = None) -> str:
    """Renews a shop licence that is 30 days old or more. Returns what
    happened: "none" (nothing to do), "renewed", "removed" (the server
    said the purchase is no longer active or this computer was released:
    Pro switches off) or "error" (no answer: nothing changes, the token
    stays good until its end date)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record or not record.get("token"):
        return "none"
    token = record["token"]
    payload = _token_payload(token, now)
    if payload is not None and not licence_server.renew_due(payload, now):
        return "none"
    try:
        code, data = _shop_call("/api/renew", {"token": token, "key": record.get("license_key", "")})
    except (requests.RequestException, TimeoutError, OSError):
        return "error"
    new_token = data.get("token")
    if code == 200 and new_token and _token_payload(new_token, now) is not None:
        _save_activation(record.get("license_key", ""), get_machine_fingerprint(), new_token)
        return "renewed"
    message = str(data.get("message") or "").lower()
    if data.get("error") in ("revoked", "seat") or "no longer active" in message or "released" in message:
        _remove_activation()
        return "removed"
    return "error"


def _renew_in_background() -> None:
    try:
        renew_quietly()
    except Exception:
        pass  # never stops the program


def start_quiet_renewal() -> threading.Thread:
    """Runs renew_quietly in a background thread. Never blocks the
    window and never raises."""
    t = threading.Thread(target=_renew_in_background, daemon=True)
    t.start()
    return t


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
