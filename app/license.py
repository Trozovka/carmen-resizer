"""
Licence activation and device lock.

Pro keys come from the captainmunar.com shop (CR-XXXXX-XXXXX-XXXXX-XXXXX).
They are checked by the licence server (see app/licence_server.py):
the server answers with a signed licence (a token) for this computer,
one computer per key. When the key is active on another computer, the
buyer is asked if it should move here (3 moves in 12 months). The
server then emails a 6-digit code to the buyer; the move is made when
that code is typed here. The first activation needs no code.
Every start checks the token offline (it lasts 12 months). When it is
30 days old or more it is renewed quietly in the background, and once a
day a silent check asks if it is still active. A refunded licence, or
one moved to another computer, ends Pro from the next start of the
program; nothing else ever does. Nothing but a shop key is a licence
key: any other text is refused without a call.
"""
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path


from app import licence_server

# The online check may never hold the window. Each wait is limited, and
# the whole call is cut off after NET_HARD_TIMEOUT_S whatever happens.
NET_CONNECT_TIMEOUT_S = 8
NET_READ_TIMEOUT_S = 12
NET_HARD_TIMEOUT_S = 20

# Older versions could be unlocked with an owner code. Such a record (no
# server token, a key that is not a shop key) keeps
# Pro for this many days from the first start of a newer version, with
# one line in Settings > Licence. Then it counts as no licence.
OWNER_CODE_GRACE_DAYS = 30
OWNER_CODE_LINE = ("This computer was unlocked with an owner code. "
                   "Enter a licence key before {date} to keep Pro.")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")
# The one fixed last day for every record without a signed licence from
# the server (an old owner code, a key of the old shop): up to and
# including this day such a record can give Pro, never after it,
# whatever date the record file holds.
OLD_RECORD_LAST_DAY = (2027, 3, 31)  # year, month, day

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
# The trial start date is kept twice: in TRIAL_FILENAME in the settings
# folder, and in a second small file in a folder of its own beside it.
# Deleting one of them does not start a new trial (see trial_days_left).
TRIAL_COPY_FOLDER_SUFFIX = "-first-start"
TRIAL_COPY_FILENAME = "first-start.json"
BUY_URL = "https://captainmunar.com/carmen/#buy"
PRO_PRICE_TEXT = "USD 12, one payment"

# The licence server's name for this program, and the first two letters
# of its shop keys.
SHOP_PRODUCT = "carmenresizer"
SHOP_KEY_PREFIX = "CR"
SHOP_PLATFORM = "windows"
# The name in the subject of the email with the move code, and the
# program's name in the line about the clock.
PRO_NAME = "Carmen Resizer Pro"
PROGRAM_NAME = "Carmen Resizer"
INVALID_KEY_MESSAGE = "This key is not valid. Check it and try again."
NO_KEY_MESSAGE = "Type your licence key first."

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


class CodeNeeded(LicenseError):
    """The buyer said yes to the move and the server wants the emailed
    6-digit code first: ask for it with request_move_code(key)."""


class MoveCodeError(LicenseError):
    """An answer while the licence is moved here with a code. stops:
    another code cannot help (only Cancel is left). clear: the code box
    is emptied (the code is used up or has run out)."""

    def __init__(self, message: str, stops: bool = False, clear: bool = False):
        super().__init__(message)
        self.stops = stops
        self.clear = clear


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
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError covers bad JSON and bytes that are not UTF-8
        return None
    return data if isinstance(data, dict) else None


def _write_record(data: dict) -> None:
    f = _activation_file()
    tmp = f.with_name(f.name + ".saving")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, f)


def _save_activation(license_key: str, fingerprint: str, token: str | None = None,
                     ended: str | None = None) -> None:
    data = {"license_key": license_key, "fingerprint": fingerprint}
    if token:
        data["token"] = token
        # The latest time seen stays with the licence (see "clock" below).
        seen = _seen if _seen is not None else _seen_of(_load_activation())
        if seen is not None:
            data["seen"] = int(seen)
    if ended:
        data["ended"] = ended
    _write_record(data)


def _remove_activation() -> None:
    try:
        _activation_file().unlink()
    except FileNotFoundError:
        pass


# --- the clock ---------------------------------------------------------------
# Offline, Pro lasts until the end date in the token. Without the lines
# below, setting the computer's clock back would stretch that for ever.
# The program remembers the latest time it has seen ("seen" in the
# licence file: its own clock at each start and every hour, or the
# server's time from any answer). A start with the clock more than 48
# hours behind that pauses Pro for this start; nothing is deleted. The
# file can be edited by a determined user: this stops the easy trick of
# turning the clock back, it is not meant to be unbreakable.

# The latest time seen, once this session has set or read it.
_seen: float | None = None
# The clock was more than 48 hours behind at this start: Pro is paused.
_clock_back = False


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) < 1e12 else None


def _seen_of(record: dict | None) -> float | None:
    return _number((record or {}).get("seen"))


def _keep_seen(seen: float) -> None:
    """Remembers the time, in the licence file too when there is a shop
    licence or an old record without a signed licence (a free version
    that never had a key gets no file)."""
    global _seen
    _seen = float(seen)
    try:
        record = _load_activation()
        if record and (record.get("token") or is_owner_code_record(record)):
            _write_record(dict(record, seen=int(seen)))
    except OSError:
        pass  # a full or locked disk must never cost Pro in this session


def _latest_seen(now: float) -> float | None:
    """The latest time this computer has certainly passed: the
    remembered time, or the issue time of the token (it comes from the
    server) when that is later."""
    record = _load_activation() or {}
    latest = _seen if _seen is not None else _seen_of(record)
    payload = _genuine_token(record.get("token"), now)
    iat = _number((payload or {}).get("iat"))
    if iat is not None and (latest is None or iat > latest):
        latest = iat
    return latest


def _genuine_token(token, now: float) -> dict | None:
    """The token's contents when it is genuine and for this program and
    this computer; its end date is not looked at."""
    if not token:
        return None
    return licence_server.check_token(token, SHOP_PRODUCT, get_machine_fingerprint(), now,
                                      public_b64=licence_server.PUBLIC_KEY_B64, allow_expired=True)


def note_local_time(now: float | None = None) -> None:
    """The local clock moved on: remember it (at the start, then every
    hour). A clock that is behind the remembered time changes nothing."""
    now = time.time() if now is None else now
    seen = _seen if _seen is not None else _seen_of(_load_activation())
    if seen is not None and now <= seen:
        return
    _keep_seen(now)


def check_clock(now: float | None = None) -> bool:
    """Once at the start. True when the clock is more than 48 hours
    behind the latest time seen: Pro pauses for this start, the key and
    the token stay. Otherwise the remembered time moves on."""
    global _seen, _clock_back
    now = time.time() if now is None else now
    record = _load_activation() or {}
    _seen = _seen_of(record)
    genuine = _genuine_token(record.get("token"), now) is not None
    # an old record without a signed licence is held to the clock too:
    # else a clock set back would keep it past OLD_RECORD_LAST_DAY
    held = genuine or is_owner_code_record(record)
    latest = _latest_seen(now)
    _clock_back = bool(held and latest is not None
                       and now < latest - licence_server.CLOCK_SLACK_SECONDS)
    if _clock_back:
        _seen = latest  # in this session only: the file is not changed
    else:
        note_local_time(now)
    return _clock_back


def clock_is_back() -> bool:
    return _clock_back


def _heard(data, now: float | None = None) -> None:
    """Any answer from the licence server. "_date" is the server's time
    (see licence_server.post); without one the local clock is used. A
    remembered time more than 48 hours ahead of the server's (the clock
    was set forward once) is put right, so that never pauses Pro later.
    Pro paused for a clock set back comes back at once when the clock
    agrees with the corrected time."""
    global _clock_back
    now = time.time() if now is None else now
    srv = _number(data.get("_date")) if isinstance(data, dict) else None
    if srv is None:
        note_local_time(now)
        return
    seen = _latest_seen(now) if _clock_back else (_seen if _seen is not None else _seen_of(_load_activation()))
    if seen is None or srv > seen or seen - srv > licence_server.CLOCK_SLACK_SECONDS:
        seen = srv
    _keep_seen(seen)
    if _clock_back and now >= seen - licence_server.CLOCK_SLACK_SECONDS:
        _clock_back = False


def _call(path: str, body: dict, now: float | None = None) -> tuple[int, dict]:
    """One call to the licence server, and the time of its answer
    noted. Raises what _shop_call raises."""
    code, data = _shop_call(path, body)
    data = data if isinstance(data, dict) else {}
    try:
        _heard(data, now)
    except Exception:
        pass  # never stops the program
    return code, data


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
    server token, and the key is not a shop key."""
    if not record or record.get("token"):
        return False
    key = str(record.get("license_key", "")).strip()
    return not licence_server.looks_like_shop_key(key, SHOP_KEY_PREFIX)


def old_record_end() -> float:
    """The first moment after OLD_RECORD_LAST_DAY (this computer's time)."""
    year, month, day = OLD_RECORD_LAST_DAY
    return time.mktime((year, month, day + 1, 0, 0, 0, 0, 0, -1))


def owner_code_until(record: dict, now: float | None = None) -> float:
    """When an owner-code record stops giving Pro: OWNER_CODE_GRACE_DAYS
    after the first time this version saw it, and never later than
    OLD_RECORD_LAST_DAY. The first date is written into the record the
    first time; a date in the record that is later than the last day
    (typed in by hand) counts as the last day."""
    now = time.time() if now is None else now
    last = old_record_end()
    saved = _number(record.get("owner_code_until"))
    if saved is not None:
        return min(saved, last)
    until = min(now + OWNER_CODE_GRACE_DAYS * 86400, last)
    if until <= now:
        return until  # the last day has passed: nothing to write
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
    computer. A record of the old owner code needs the computer's
    fingerprint to match, and works only until its end date (see
    owner_code_until)."""
    now = time.time() if now is None else now
    record = _load_activation()
    if not record:
        return False
    if record.get("token") or licence_server.looks_like_shop_key(record.get("license_key", ""), SHOP_KEY_PREFIX):
        if _clock_back:
            return False  # paused for this start (see check_clock)
        return _token_payload(record.get("token"), now) is not None
    if record.get("fingerprint") != get_machine_fingerprint():
        return False
    if _clock_back:
        return False  # paused for this start (see check_clock)
    return now < owner_code_until(record, now)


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


def _shop_call(path: str, body: dict) -> tuple[int, dict]:
    """One call to the licence server with the same hard limit: (status
    code, answer). Raises requests.RequestException or TimeoutError when
    there is no answer. Tests replace this function."""
    return _run_with_deadline(
        lambda: licence_server.post(path, body, timeout=(NET_CONNECT_TIMEOUT_S, NET_READ_TIMEOUT_S)))


def _activate_shop_key(license_key: str, move: bool = False, code: str | None = None) -> None:
    fingerprint = get_machine_fingerprint()
    body = {"key": license_key, "mid": fingerprint, "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    if move:
        # Only after the buyer said yes to moving the licence here.
        body["move"] = True
    body["caps"] = list(licence_server.MOVE_CAPS)
    with_code = bool(move and code)
    if with_code:
        body["code"] = code
    try:
        status, data = _call("/api/activate", body)
    except Exception as e:
        if with_code:
            raise MoveCodeError(licence_server.MOVE_CODE_OFFLINE) from e
        raise LicenseError(UNREACHABLE_MESSAGE) from e
    token = data.get("token")
    if status == 200 and token and _token_payload(token) is not None:
        _save_activation(license_key, fingerprint, token)
        _clear_notice()
        return
    if with_code:
        raise MoveCodeError(licence_server.move_code_line(status, data),
                            stops=licence_server.move_code_stops(status, data),
                            clear=data.get("error") == "code_dead")
    if status == 409 and data.get("error") == "seats" and "can_move" in data and not move:
        # Active on another computer: ask, or say when a move is possible.
        question = licence_server.move_question(data)
        if question:
            raise MoveQuestion(question)
        raise LicenseError(licence_server.move_refused(data))
    if status == 409 and data.get("error") == "code_needed" and move:
        raise CodeNeeded(str(data.get("message") or "").strip()[:300])
    message = str(data.get("message") or "").strip()
    if 400 <= status < 500 and message:
        # The server's sentences are written for the user already
        # ("This licence key is not valid for this product.", seats full).
        raise LicenseError(message[:300])
    raise LicenseError(licence_server.UNEXPECTED_ANSWER)


def request_move_code(license_key: str) -> str | None:
    """Asks the server to email the 6-digit code for moving the licence
    to this computer. Returns the masked address the code went to, or
    None when no code is needed (this computer holds the place, or a
    place is free: just activate). Raises MoveCodeError with the
    sentence to show."""
    license_key = (license_key or "").strip()
    body = {"key": license_key, "mid": get_machine_fingerprint(),
            "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    try:
        status, data = _call("/api/movecode", body)
    except Exception as e:
        raise MoveCodeError(licence_server.MOVE_CODE_OFFLINE) from e
    if status == 200:
        if data.get("needed") is False:
            return None
        to = data.get("to")
        if data.get("ok") is True and isinstance(to, str) and to.strip():
            return to.strip()[:80]
        raise MoveCodeError(licence_server.MOVE_CODE_OFFLINE)
    raise MoveCodeError(licence_server.move_code_line(status, data),
                        stops=licence_server.move_code_stops(status, data))


def activate(license_key: str, move: bool = False, code: str | None = None) -> None:
    """
    Full first-launch activation. Raises LicenseError with a message safe
    to show directly to the user on any failure, and MoveQuestion when
    the key is active on another computer and can move here. move=True
    only after the buyer said yes to that question; the server then
    answers CodeNeeded. code: the 6 digits from the email, with move
    (typed text is cleaned here: spaces out, exactly 6 digits or a
    MoveCodeError without any call).
    """
    license_key = (license_key or "").strip()
    if licence_server.looks_like_shop_key(license_key, SHOP_KEY_PREFIX):
        if code is not None:
            digits = licence_server.clean_code(code)
            if digits is None:
                raise MoveCodeError(licence_server.code_problem(code))
            _activate_shop_key(license_key, move=True, code=digits)
            return
        _activate_shop_key(license_key, move=move)
        return
    if not license_key:
        raise LicenseError(NO_KEY_MESSAGE)
    # Not a shop key: no call is made for it.
    raise LicenseError(INVALID_KEY_MESSAGE)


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
        code, data = _call("/api/renew", {"token": token, "key": record.get("license_key", "")}, now)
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
        return "none"  # no shop licence
    token = record["token"]
    payload = _token_payload(token, now)
    if payload is None:
        return "none"  # not good here now: the renewal deals with it
    state = _check_state()
    last, tried = float(state.get("last", 0) or 0), float(state.get("tried", 0) or 0)
    if last > now or tried > now:  # clock set back
        last = tried = 0
    # While Pro is paused for the clock, the check is not held back by
    # the once-a-day rule: its answer carries the server's time.
    if ((now - last < licence_server.CHECK_EVERY_SECONDS and not _clock_back)
            or now - tried < licence_server.CHECK_RETRY_SECONDS):
        return "none"
    body = {"key": record.get("license_key", ""), "mid": payload["mid"],
            "platform": SHOP_PLATFORM, "product": SHOP_PRODUCT}
    try:
        code, data = _call("/api/check", body, now)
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


def begin_session(now: float | None = None) -> str | None:
    """Called once when the program starts, before anything asks for
    the plan. A licence the server ended during an earlier session
    switches off now: the record is removed and one neutral sentence is
    kept for the licence screen. Returns that sentence when it happened
    at this start. Then the clock is looked at (see check_clock): with
    the clock set back, Pro pauses for this start and the line about it
    is returned (at every such start). Else None. Never raises."""
    try:
        record = _load_activation()
        if not record or record.get("ended") not in ("refunded", "freed"):
            if check_clock(now):
                return licence_server.clock_back_line(PROGRAM_NAME)
            return None
        reason = record["ended"]
        _remove_activation()
        check_clock(now)  # no licence any more: nothing is paused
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
      owner_line    Pro from the old owner code, until a date
      clock_line    Pro is paused: the clock is set back"""
    now = time.time() if now is None else now
    out = {"offline_line": "", "renew_line": "", "notice": "", "can_move_away": False,
           "owner_line": "", "clock_line": ""}
    try:
        record = _load_activation() or {}
        token = record.get("token")
        if is_owner_code_record(record):
            if has_valid_local_activation(now):
                out["owner_line"] = owner_code_line(owner_code_until(_load_activation() or record, now))
        elif token and _clock_back and _genuine_token(token, now) is not None:
            out["clock_line"] = licence_server.clock_back_line(PROGRAM_NAME)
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
        code, data = _call("/api/release", body)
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
    for fn in (note_local_time, renew_quietly, check_quietly):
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


def _trial_copy_file() -> Path:
    """The second copy of the trial start date: beside the settings
    folder, not inside it."""
    d = app_data_dir()
    return d.parent / (d.name + TRIAL_COPY_FOLDER_SUFFIX) / TRIAL_COPY_FILENAME


def _trial_copy_check(started: float) -> str:
    """Ties the second copy to this program on this computer."""
    text = f"{APP_DATA_FOLDER_NAME}:{get_machine_fingerprint()}:{float(started)!r}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _read_trial_start(f: Path, second_copy: bool = False) -> float | None:
    """The start date in one of the two files; None when the file is not
    there. Raises ValueError for a file that cannot be read, and for a
    second copy whose date was changed or that is from another computer."""
    if not f.is_file():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        started = float(data["started"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("trial file not readable") from e
    if started != started or abs(started) == float("inf"):
        raise ValueError("trial start is not a date")
    if second_copy and data.get("check") != _trial_copy_check(started):
        raise ValueError("second copy does not belong here")
    return started


def _write_trial_copy(started: float) -> None:
    """Never raises: a second copy that cannot be written costs nothing."""
    try:
        f = _trial_copy_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"started": started, "check": _trial_copy_check(started)}),
                     encoding="utf-8")
    except OSError:
        pass


def trial_days_left(now: float | None = None) -> int:
    """Days of the free Pro trial still left on this computer. The first
    call writes the start date, in two places. When one of the two is
    missing it is written again from the other; when they differ, the
    earlier date counts and both are set to it. A file that cannot be
    read, or a first start date that cannot be written, counts as a
    trial that is over: the free tools still work. Nothing here calls
    the licence server."""
    now = time.time() if now is None else now
    main = _trial_file()
    try:
        first = _read_trial_start(main)
        second = _read_trial_start(_trial_copy_file(), second_copy=True)
    except ValueError:
        return 0
    known = [t for t in (first, second) if t is not None]
    started = min(known) if known else now
    if first != started:
        try:
            main.write_text(json.dumps({"started": started}), encoding="utf-8")
        except OSError:
            if not known:
                return 0
    if second != started:
        _write_trial_copy(started)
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
