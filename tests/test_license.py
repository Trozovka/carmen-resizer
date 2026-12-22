"""The licence on this computer: the computer's code, the record on
disk, a call that hangs or fails. Nothing goes over the network."""
import json

import pytest
import requests

from app import licence_server as ls
from app import license as license_mod
from test_shop_licence import SHOP_KEY, _b64u, _keys, make_token


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    """Never touch the real per-user app data folder during tests."""
    fake_dir = tmp_path / "app_data"
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    fake_dir.mkdir(parents=True, exist_ok=True)
    yield fake_dir


def _no_call(*args, **kwargs):
    raise AssertionError("should not call the network")


def test_get_machine_fingerprint_is_stable():
    a = license_mod.get_machine_fingerprint()
    assert a == license_mod.get_machine_fingerprint()
    assert len(a) == 64


def test_no_local_activation_by_default():
    assert license_mod.has_valid_local_activation() is False


def test_activate_network_failure_raises_clear_error(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("boom")))
    with pytest.raises(license_mod.LicenseError, match="internet"):
        license_mod.activate(SHOP_KEY)
    assert license_mod.has_valid_local_activation() is False


def test_ensure_licensed_skips_network_when_local_record_matches(monkeypatch):
    monkeypatch.setattr(license_mod, "_shop_call", lambda path, body: (200, {"token": make_token()}))
    license_mod.activate(SHOP_KEY)
    monkeypatch.setattr(license_mod, "_shop_call", _no_call)
    monkeypatch.setattr(requests, "post", _no_call)
    assert license_mod.ensure_licensed() is True


def test_local_record_with_wrong_fingerprint_is_not_trusted():
    record = {"license_key": "SOME-KEY", "fingerprint": "not-this-machines-fingerprint"}
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(record))
    assert license_mod.has_valid_local_activation() is False


@pytest.mark.parametrize("key", ["", "   ", None])
def test_empty_licence_key_rejected_before_network_call(monkeypatch, key):
    monkeypatch.setattr(requests, "post", _no_call)
    with pytest.raises(license_mod.LicenseError, match="Type your licence key first"):
        license_mod.activate(key)


def test_no_hardcoded_bypass_key_exists():
    assert not hasattr(license_mod, "OWNER_OVERRIDE_KEY")


OLD_SHOP_KEY = "ABCD1234-EF567890-12345678-9ABCDEF0"  # the old shop's key form, made up


@pytest.mark.parametrize("key", [OLD_SHOP_KEY, "ANY-KEY-AT-ALL", "CR-ABCDE", "CP-ABCDE-FGH12-34567-89XYZ",
                                 "CR-ABCDE-FGH12-34567-89XYZ-EXTRA", "x" * 5000, "'; drop table --"])
def test_a_text_that_is_not_a_shop_key_is_refused_without_any_call(monkeypatch, key):
    monkeypatch.setattr(requests, "post", _no_call)
    monkeypatch.setattr(license_mod, "_shop_call", _no_call)
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(key)
    assert str(e.value) == "This key is not valid. Check it and try again."
    assert license_mod.has_valid_local_activation() is False
    assert not (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).exists()


# --- the online check can never hang the window --------------------------------

def test_request_is_sent_with_connect_and_read_timeouts(monkeypatch):
    sent = {}

    class Answer:
        status_code = 200
        headers = {}

        def json(self):
            return {"token": make_token()}

    monkeypatch.setattr(requests, "post", lambda url, json, timeout: sent.update(url=url, timeout=timeout) or Answer())
    license_mod.activate(SHOP_KEY)
    assert sent["timeout"] == (license_mod.NET_CONNECT_TIMEOUT_S, license_mod.NET_READ_TIMEOUT_S)
    assert sent["url"] == ls.SERVER_URL + "/api/activate"


def test_dead_network_is_cut_off_by_the_hard_timeout(monkeypatch):
    import threading
    import time

    release = threading.Event()

    def hangs_forever(*args, **kwargs):
        release.wait(30)  # a connection that never answers and never fails

    monkeypatch.setattr(requests, "post", hangs_forever)
    monkeypatch.setattr(license_mod, "NET_HARD_TIMEOUT_S", 0.3)
    started = time.monotonic()
    with pytest.raises(license_mod.LicenseError) as err:
        license_mod.activate(SHOP_KEY)
    took = time.monotonic() - started
    release.set()
    assert took < 3, f"the check held on for {took:.1f} s"
    assert "internet" in str(err.value)
    assert not license_mod.has_valid_local_activation()  # nothing was saved


def test_hard_timeout_is_a_sane_number():
    assert 5 <= license_mod.NET_HARD_TIMEOUT_S <= 30
