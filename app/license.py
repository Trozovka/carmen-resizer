"""
Licence activation and device lock.

Two kinds of Pro key:
  - Keys from the captainmunar.com shop (CR-XXXXX-XXXXX-XXXXX-XXXXX).
    They are checked by the licence server (see app/licence_server.py):
    the server answers with a signed licence (a token) for this computer,
    one computer per key. When the key is active on another computer,
    the buyer is asked if it should move here (3 moves in 12 months).
    Every start checks the token offline (it lasts 12 months). When it
    is 30 days old or more it is renewed quietly in the background, and
    once a day a silent check asks if it is still active. A refunded
    licence, or one moved to another computer, ends Pro from the next
    start of the program; nothing else ever does.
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
import re
import shutil
import sys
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

# A Gumroad licence key is four groups of 8 hex digits
# (85DB562A-C11D4B06-A2335A6B-8C079166).
GUMROAD_KEY_PATTERN = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{8}){3}")

# Older versions could be unlocked with an owner code. Such a record (no
# server token, a key that is neither a shop key nor a Gumroad key) keeps
# Pro for this many days from the first start of a newer version, with
# one line in Settings > Licence. Then it counts as no licence.
OWNER_CODE_GRACE_DAYS = 30
OWNER_CODE_LINE = ("This computer was unlocked with an owner code. "
                   "Enter a licence key before {date} to keep Pro.")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")

APP_DATA_FOLDER_NAME = "CarmenResizer"
# The folder of versions up to 1.2.0 (Simple Photo & Video Resizer). Its
# files are copied once into the new folder; the old folder is left as it is.
OLD_APP_DATA_FOLDER_NAME = "SimplePhotoVideoResizer"
ACTIVATION_FILENAME = "activation.json"
# When the silent daily check last had an answer, and the one sentence
# left for the buyer after Pro ended at a start of the program.
CHECK_FILENAME = "licence-check.json"
NOTICE_FILENAME = "licence-notice.json"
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


class MoveQuestion(LicenseError):
    """The key is active on another computer and can move here. The
    program asks the buyer (question text); on yes it calls
    activate(key, move=True)."""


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
    registry without admin rights. On Linux it is the system's
    /etc/machine-id (made once when the system is installed, readable
    by every user). Elsewhere it falls back to a MAC-address-derived
    value, purely so this module can be exercised during development.
    Only the SHA-256 of it ever leaves the computer.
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
        raw = _linux_machine_id() or f"dev-fallback-{uuid.getnode()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _linux_machine_id() -> str | None:
    """The machine ID of a Linux system, or None (not Linux, or no ID)."""
    if not sys.platform.startswith("linux"):
        return None
    for name in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            text = Path(name).read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if text:
            return text
    return None


def _load_activation() -> dict | None:
    f = _activation_file()
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_activation(license_key: str, fingerprint: str, token: str | None = None,
                     ended: str | None = None) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    if token:
        data["token"] = token
    if ended:
        data["ended"] = ended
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


def is_owner_code_record(record: dict | None) -> bool:
    """True for a record saved by the owner code of an older version: no
    server token, and the key is neither a shop key nor a Gumroad key."""
    if not record or record.get("token"):
        return False
    key = str(record.get("license_key", "")).strip()
    if licence_server.looks_like_shop_key(key, SHOP_KEY_PREFIX):
        return False
    return GUMROAD_KEY_PATTERN.fullmatch(key) is None


def owner_code_until(record: dict, now: float | None = None) -> float:
    """When an owner-code record stops giving Pro: OWNER_CODE_GRACE_DAYS
    after the first time this version saw it. That date is written into
    the record the first time."""
    now = time.time() if now is None else now
    try:
        return float(record["owner_code_until"])
    except (KeyError, TypeError, ValueError):
        pass
    until = now + OWNER_CODE_GRACE_DAYS * 86400
    try:
        f = _activation_file()
        tmp = f.with_name(f.name + ".saving")
        tmp.write_text(json.dumps(dict(record, owner_code_until=until)), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass
    return until


def owner_code_line(until: float) -> str:
    t = time.localtime(until)
    return OWNER_CODE_LINE.format(date=f"{t.tm_mday} {_MONTHS[t.tm_mon - 1]} {t.tm_year}")


def has_valid_local_activation(now: float | None = None) -> bool:
    """True if this machine already has a matching activation record —
    no internet needed. This is what makes every launch after the first
    work fully offline. A shop key needs a good signed token for this
    computer; an older Gumroad record (no token) needs the matching
    fingerprint, as before. A record of the old owner code also needs
    the fingerprint, and works only until its end date (see
    owner_code_until)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record:
        return False
    if record.get("token"):
        return _token_payload(record.get("token"), now) is not None
    if record.get("fingerprint") != get_machine_fingerprint():
        return False
    if is_owner_code_record(record):
        return now < owner_code_until(record, now)
    return True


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


def _activate_shop_key(license_key: str, move: bool = False) -> None:
    fingerprint = get_machine_fingerprint()
    body = {"key": license_key, "mid": fingerprint, "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    if move:
        # Only after the buyer said yes to moving the licence here.
        body["move"] = True
    try:
        code, data = _shop_call("/api/activate", body)
    except (requests.RequestException, TimeoutError, OSError) as e:
        raise LicenseError(UNREACHABLE_MESSAGE) from e
    token = data.get("token")
    if code == 200 and token and _token_payload(token) is not None:
        _save_activation(license_key, fingerprint, token)
        _clear_notice()
        return
    if code == 409 and data.get("error") == "seats" and "can_move" in data and not move:
        # Active on another computer: ask, or say when a move is possible.
        question = licence_server.move_question(data)
        if question:
            raise MoveQuestion(question)
        raise LicenseError(licence_server.move_refused(data))
    message = str(data.get("message") or "").strip()
    if 400 <= code < 500 and message:
        # The server's sentences are written for the user already
        # ("This licence key is not valid for this product.", seats full).
        raise LicenseError(message[:300])
    raise LicenseError("Unexpected answer from the licence server. Please try again.")


def activate(license_key: str, move: bool = False) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure, and MoveQuestion when
    the key is active on another computer and can move here. move=True
    only after the buyer said yes to that question.
    """
    license_key = (license_key or "").strip()
    if licence_server.looks_like_shop_key(license_key, SHOP_KEY_PREFIX):
        _activate_shop_key(license_key, move=move)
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


def _mark_ended(token: str, reason: str) -> bool:
    """Notes that the server ended Pro on this computer. Pro goes on
    until the program is closed; begin_session() switches it off at the
    next start. Only the record the answer was about is marked (not a
    key entered again in the meantime)."""
    record = _load_activation()
    if not record or record.get("token") != token:
        return False
    _save_activation(record.get("license_key", ""), record.get("fingerprint", ""), token, ended=reason)
    return True


def renew_quietly(now: float | None = None) -> str:
    """Renews a shop licence that is 30 days old or more. Returns what
    happened: "none" (nothing to do), "renewed", "ended" (the server
    said the purchase is no longer active or this computer was released:
    Pro switches off at the next start) or "error" (no answer: nothing
    changes, the token stays good until its end date)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record or not record.get("token") or record.get("ended"):
        return "none"
    token = record["token"]
    payload = _token_payload(token, now)
    if payload is not None and not licence_server.renew_due(payload, now):
        return "none"
    try:
        code, data = _shop_call("/api/renew", {"token": token, "key": record.get("license_key", "")})
    except Exception:
        return "error"
    data = data if isinstance(data, dict) else {}
    new_token = data.get("token")
    if code == 200 and new_token and _token_payload(new_token, now) is not None:
        current = _load_activation() or {}
        if current.get("token") == token:  # not replaced meanwhile
            _save_activation(record.get("license_key", ""), get_machine_fingerprint(), new_token)
        return "renewed"
    reason = licence_server.renew_says_ended(code, data)
    if reason and _mark_ended(token, reason):
        return "ended"
    return "error"


def _check_state() -> dict:
    try:
        d = json.loads((app_data_dir() / CHECK_FILENAME).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_check_state(state: dict) -> None:
    try:
        (app_data_dir() / CHECK_FILENAME).write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def check_quietly(now: float | None = None) -> str:
    """The silent daily check. At most once a day, only with a shop
    licence that is good on this computer. Sends only the key, this
    computer's code from the token (a SHA-256, never the raw ID), the
    platform and the product. Returns "none" (nothing to do), "ok"
    (the server answered and Pro stays: ok or unknown), "ended"
    (refunded or freed: Pro switches off at the next start) or "error"
    (no answer, busy or an error page: nothing changes, try again in an
    hour)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record or not record.get("token") or record.get("ended"):
        return "none"  # no shop licence (older keys skip the check)
    token = record["token"]
    payload = _token_payload(token, now)
    if payload is None:
        return "none"  # not good here now: the renewal deals with it
    state = _check_state()
    last, tried = float(state.get("last", 0) or 0), float(state.get("tried", 0) or 0)
    if last > now or tried > now:  # clock set back
        last = tried = 0
    if now - last < licence_server.CHECK_EVERY_SECONDS or now - tried < licence_server.CHECK_RETRY_SECONDS:
        return "none"
    body = {"key": record.get("license_key", ""), "mid": payload["mid"],
            "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    try:
        code, data = _shop_call("/api/check", body)
    except Exception:
        code, data = 0, {}
    if code != 200:
        _save_check_state({"last": last, "tried": now})
        return "error"
    _save_check_state({"last": now, "tried": now})
    reason = licence_server.check_says_ended(code, data)
    if reason and _mark_ended(token, reason):
        return "ended"
    return "ok"


def begin_session() -> str | None:
    """Called once when the program starts, before anything asks for
    the plan. A licence the server ended during an earlier session
    switches off now: the record is removed and one neutral sentence is
    kept for the licence screen. Returns that sentence when it happened
    at this start, else None. Never raises."""
    try:
        record = _load_activation()
        if not record or record.get("ended") not in ("refunded", "freed"):
            return None
        reason = record["ended"]
        _remove_activation()
        (app_data_dir() / NOTICE_FILENAME).write_text(json.dumps({"reason": reason}), encoding="utf-8")
        return licence_server.ended_line(reason)
    except Exception:
        return None


def _clear_notice() -> None:
    try:
        (app_data_dir() / NOTICE_FILENAME).unlink()
    except OSError:
        pass


def licence_lines(now: float | None = None) -> dict:
    """The quiet lines of the licence screen. Never raises, never needs
    internet:
      offline_line  Pro needs to go online soon (from 60 days before the end)
      renew_line    the 12 months offline have passed: go online once
      notice        Pro ended at a start (refunded, or now on another computer)
      can_move_away a shop licence is active here ("Move to another computer")
      owner_line    Pro from the old owner code, until a date"""
    now = time.time() if now is None else now
    out = {"offline_line": "", "renew_line": "", "notice": "", "can_move_away": False,
           "owner_line": ""}
    try:
        record = _load_activation() or {}
        token = record.get("token")
        if is_owner_code_record(record):
            if has_valid_local_activation(now):
                out["owner_line"] = owner_code_line(owner_code_until(_load_activation() or record, now))
        elif token:
            payload = _token_payload(token, now)
            if payload is not None:
                days = licence_server.offline_days_left(payload, now)
                if days:
                    out["offline_line"] = licence_server.offline_line(days)
                out["can_move_away"] = True
            elif licence_server.check_token(token, SHOP_PRODUCT, get_machine_fingerprint(), now,
                                            public_b64=licence_server.PUBLIC_KEY_B64,
                                            allow_expired=True) is not None:
                out["renew_line"] = licence_server.RENEW_LINE
        elif not record:
            f = app_data_dir() / NOTICE_FILENAME
            if f.is_file():
                reason = json.loads(f.read_text(encoding="utf-8")).get("reason", "")
                out["notice"] = licence_server.ended_line(reason)
    except Exception:
        pass
    return out


def move_away() -> str:
    """ "Move to another computer" on this computer: frees its place on
    the licence (this counts as a move on the server). Returns the
    sentence to show. On ok the key and token are deleted here; on any
    error Pro and the token stay and LicenseError carries the sentence."""
    record = _load_activation()
    if not record or not record.get("token"):
        raise LicenseError("There is no licence on this computer to move.")
    payload = _token_payload(record["token"])
    mid = payload["mid"] if payload else get_machine_fingerprint()
    body = {"key": record.get("license_key", ""), "mid": mid, "platform": SHOP_PLATFORM}
    try:
        code, data = _shop_call("/api/release", body)
    except Exception as e:
        raise LicenseError(UNREACHABLE_MESSAGE) from e
    data = data if isinstance(data, dict) else {}
    if code == 200 and data.get("ok") is True:
        _remove_activation()
        _clear_notice()
        return licence_server.RELEASE_DONE
    message = str(data.get("message") or "").strip()
    if 400 <= code < 500 and message:
        raise LicenseError(message[:300])
    raise LicenseError("Unexpected answer from the licence server. Please try again.")


def _background_round() -> None:
    for fn in (renew_quietly, check_quietly):
        try:
            fn()
        except Exception:
            pass  # never stops the program


def _background_loop(first_wait: float, every: float, rounds: int | None) -> None:
    time.sleep(first_wait)
    n = 0
    while True:
        _background_round()
        n += 1
        if rounds is not None and n >= rounds:
            return
        time.sleep(every)


def start_quiet_renewal(first_wait: float = 20.0, every: float = 3600.0,
                        rounds: int | None = None) -> threading.Thread:
    """Renewal and the daily check in one background thread: first a
    little after the start, then every hour (each does its work only
    when it is due). Never blocks the window and never raises."""
    t = threading.Thread(target=_background_loop, args=(first_wait, every, rounds), daemon=True)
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
        if has_valid_local_activation(now):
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
