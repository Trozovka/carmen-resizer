"""Shop keys (CR-...) checked by the licence server, with a throwaway
signing key made here: the real server key is never used."""
import base64
import hashlib
import json
import time
from unittest.mock import MagicMock, patch

import pytest
import requests

from app import licence_server as ls
from app import license as license_mod

SHOP_KEY = "CR-ABCDE-FGH12-34567-89XYZ"
OLD_SHOP_KEY = "ABCD1234-EF567890-12345678-9ABCDEF0"  # the old shop's key form, made up
SEED = hashlib.sha256(b"carmen resizer test key, not a real one").digest()


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _encode(P) -> bytes:
    zi = ls._inv(P[2])
    x, y = P[0] * zi % ls._p, P[1] * zi % ls._p
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _keys():
    h = hashlib.sha512(SEED).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:], _encode(ls._mul(a, ls._G))


def _sign(msg: bytes) -> bytes:
    a, prefix, pub = _keys()
    r = int.from_bytes(hashlib.sha512(prefix + msg).digest(), "little") % ls._L
    R = _encode(ls._mul(r, ls._G))
    k = int.from_bytes(hashlib.sha512(R + pub + msg).digest(), "little") % ls._L
    return R + ((r + k * a) % ls._L).to_bytes(32, "little")


def make_token(mid=None, iat=None, product="carmenresizer", days=365):
    iat = int(time.time()) if iat is None else int(iat)
    mid = mid or license_mod.get_machine_fingerprint()
    payload = {"v": 1, "p": product, "lid": "abc", "plan": "premium", "mid": mid,
               "pf": "windows", "iat": iat, "exp": iat + days * 86400}
    body = _b64u(json.dumps(payload).encode("utf-8"))
    return body + "." + _b64u(_sign(body.encode("ascii")))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    d = tmp_path / "app_data"
    d.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: d)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    calls = []
    answers = {}

    def fake_call(path, body):
        calls.append((path, body))
        ans = answers.get(path)
        if isinstance(ans, Exception):
            raise ans
        return ans

    monkeypatch.setattr(license_mod, "_shop_call", fake_call)
    return d, calls, answers


def _record(d):
    f = d / license_mod.ACTIVATION_FILENAME
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def _save(d, token):
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint(), "token": token}))


def test_throwaway_signer_makes_tokens_the_program_accepts(setup):
    t = make_token()
    assert ls.check_token(t, "carmenresizer", license_mod.get_machine_fingerprint(), time.time(),
                          public_b64=ls.PUBLIC_KEY_B64)["plan"] == "premium"


def test_shop_key_shape():
    assert ls.looks_like_shop_key(SHOP_KEY, "CR")
    assert ls.looks_like_shop_key(SHOP_KEY.lower(), "CR")
    assert not ls.looks_like_shop_key("CP-ABCDE-FGH12-34567-89XYZ", "CR")
    assert not ls.looks_like_shop_key(OLD_SHOP_KEY, "CR")


def test_shop_key_activates_through_the_server_and_saves_the_token(setup, monkeypatch):
    d, calls, answers = setup
    token = make_token()
    answers["/api/activate"] = (200, {"token": token})
    license_mod.activate(SHOP_KEY)
    path, body = calls[0]
    assert path == "/api/activate"
    assert body == {"key": SHOP_KEY, "mid": license_mod.get_machine_fingerprint(),
                    "platform": "windows", "product": "carmenresizer", "caps": ["movecode"]}
    assert len(body["mid"]) == 64
    rec = _record(d)
    assert rec["token"] == token and rec["license_key"] == SHOP_KEY
    assert license_mod.has_valid_local_activation() is True
    assert license_mod.status()["plan"] == "pro"


def test_server_sentence_is_shown_for_a_refused_shop_key(setup):
    d, _, answers = setup
    msg = "Already active on 2 computers. Release one first."
    answers["/api/activate"] = (409, {"error": "seats", "message": msg})
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert str(e.value) == msg
    assert _record(d) is None


def test_no_network_keeps_the_plain_wording(setup):
    _, _, answers = setup
    answers["/api/activate"] = TimeoutError("no answer")
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert "internet connection" in str(e.value)


def test_shop_call_has_the_hard_time_limit(monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(requests, "post", lambda *a, **k: release.wait(30))
    monkeypatch.setattr(license_mod, "NET_HARD_TIMEOUT_S", 0.3)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        license_mod._shop_call("/api/activate", {})
    release.set()
    assert time.monotonic() - started < 3


def test_shop_call_sends_json_to_the_licence_server():
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"token": "x"}
    with patch.object(requests, "post", return_value=resp) as post:
        assert license_mod._shop_call("/api/activate", {"key": "k"}) == (200, {"token": "x"})
    assert post.call_args.args[0] == "https://licence.captainmunar.com/api/activate"
    assert post.call_args.kwargs["json"] == {"key": "k"}


def test_a_token_for_another_computer_or_program_is_refused(setup):
    d, _, answers = setup
    for token in (make_token(mid="0" * 64), make_token(product="carmenpdf")):
        answers["/api/activate"] = (200, {"token": token})
        with pytest.raises(license_mod.LicenseError):
            license_mod.activate(SHOP_KEY)
        assert _record(d) is None


def test_local_check_needs_a_good_token(setup):
    d, _, _ = setup
    _save(d, make_token())
    assert license_mod.has_valid_local_activation() is True
    # another computer's token, a broken one, an expired one
    for token in (make_token(mid="1" * 64), make_token()[:-4] + "AAAA",
                  make_token(iat=time.time() - 400 * 86400)):
        _save(d, token)
        assert license_mod.has_valid_local_activation() is False
        assert license_mod.status()["plan"] != "pro"


def test_a_record_made_by_hand_gives_no_pro(setup):
    """A shop key of the right shape with this computer's own code, and
    no signed licence from the server: no Pro, now or later, and the
    program never calls the server for it."""
    d, calls, _ = setup
    fp = license_mod.get_machine_fingerprint()
    f = d / license_mod.ACTIVATION_FILENAME
    (d / license_mod.TRIAL_FILENAME).write_text(json.dumps({"started": time.time() - 400 * 86400}))
    for record in ({"license_key": SHOP_KEY, "fingerprint": fp},
                   {"license_key": SHOP_KEY, "fingerprint": fp, "token": ""},
                   {"license_key": SHOP_KEY, "fingerprint": fp, "token": None},
                   {"license_key": SHOP_KEY, "fingerprint": fp, "token": "made.up"},
                   {"license_key": SHOP_KEY.lower(), "fingerprint": fp},
                   {"license_key": SHOP_KEY, "fingerprint": fp, "owner_code_until": time.time() + 9e8}):
        f.write_text(json.dumps(record))
        assert license_mod.has_valid_local_activation() is False, record
        assert license_mod.status() == {"plan": "free", "trial_days_left": 0}, record
        assert license_mod.pro_allowed() is False, record
        assert license_mod.licence_lines()["owner_line"] == "", record
        if not record.get("token"):
            assert license_mod.renew_quietly() == "none" and license_mod.check_quietly() == "none"
    assert calls == []


def test_a_signed_licence_still_gives_pro_as_before(setup):
    d, _, _ = setup
    _save(d, make_token())
    before = (d / license_mod.ACTIVATION_FILENAME).read_bytes()
    assert license_mod.status(time.time() + 300 * 86400)["plan"] == "pro"
    assert (d / license_mod.ACTIVATION_FILENAME).read_bytes() == before


def test_fresh_token_is_not_renewed(setup):
    d, calls, _ = setup
    _save(d, make_token())
    assert license_mod.renew_quietly() == "none"
    assert calls == []


def test_a_record_without_a_server_licence_is_never_renewed(setup):
    d, calls, _ = setup
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": OLD_SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint()}))
    assert license_mod.renew_quietly() == "none"
    assert calls == []


def test_old_token_is_renewed_and_saved(setup):
    d, calls, answers = setup
    old = make_token(iat=time.time() - 31 * 86400)
    _save(d, old)
    new = make_token()
    answers["/api/renew"] = (200, {"token": new})
    assert license_mod.renew_quietly() == "renewed"
    assert calls == [("/api/renew", {"token": old, "key": SHOP_KEY})]
    assert _record(d)["token"] == new
    assert license_mod.has_valid_local_activation() is True


@pytest.mark.parametrize("code,data", [
    (403, {"error": "revoked", "message": "This licence is no longer active."}),
    (409, {"error": "seat", "message": "This device was released. Activate again."}),
])
def test_refunded_or_released_licence_switches_pro_off(setup, code, data):
    d, _, answers = setup
    _save(d, make_token(iat=time.time() - 31 * 86400))
    answers["/api/renew"] = (code, data)
    assert license_mod.renew_quietly() == "ended"
    # never in the middle of a session
    assert license_mod.status()["plan"] == "pro"
    assert license_mod.begin_session()
    assert _record(d) is None
    assert license_mod.status()["plan"] != "pro"


@pytest.mark.parametrize("answer", [TimeoutError("x"), requests.ConnectionError("x"),
                                    (500, {})])
def test_no_answer_changes_nothing(setup, answer):
    d, _, answers = setup
    old = make_token(iat=time.time() - 31 * 86400)
    _save(d, old)
    answers["/api/renew"] = answer
    assert license_mod.renew_quietly() == "error"
    assert _record(d)["token"] == old
    assert license_mod.has_valid_local_activation() is True


def test_background_renewal_never_raises(setup, monkeypatch):
    def boom(now=None):
        raise RuntimeError("anything at all")
    monkeypatch.setattr(license_mod, "renew_quietly", boom)
    monkeypatch.setattr(license_mod, "check_quietly", boom)
    t = license_mod.start_quiet_renewal(first_wait=0, rounds=1)
    t.join(5)
    assert not t.is_alive()
