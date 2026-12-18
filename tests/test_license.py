import json
from unittest.mock import MagicMock, patch

import pytest

from app import license as license_mod


@pytest.fixture(autouse=True)
def isolated_app_data(tmp_path, monkeypatch):
    """Never touch the real per-user app data folder during tests."""
    fake_dir = tmp_path / "app_data"
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: fake_dir)
    fake_dir.mkdir(parents=True, exist_ok=True)
    yield fake_dir


def _fake_response(payload, status=200):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status
    return resp


def test_get_machine_fingerprint_is_stable():
    fp1 = license_mod.get_machine_fingerprint()
    fp2 = license_mod.get_machine_fingerprint()
    assert fp1 == fp2
    assert len(fp1) == 64  # sha256 hex digest


def test_no_local_activation_by_default():
    assert license_mod.has_valid_local_activation() is False


def test_activate_first_use_saves_local_record():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FA4E0000-0000ABCD-1111EEEE-2222FFFF")

    assert license_mod.has_valid_local_activation() is True

    record = json.loads((license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).read_text())
    assert record["license_key"] == "FA4E0000-0000ABCD-1111EEEE-2222FFFF"
    assert record["fingerprint"] == license_mod.get_machine_fingerprint()


def test_activate_fifth_use_is_allowed():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 5})):
        license_mod.activate("FA4E0001-0000ABCD-1111EEEE-2222FFFF")

    assert license_mod.has_valid_local_activation() is True


def test_activate_sixth_use_is_refused():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 6})):
        with pytest.raises(license_mod.LicenseError, match="activated 5 times"):
            license_mod.activate("FA4E0002-0000ABCD-1111EEEE-2222FFFF")

    assert license_mod.has_valid_local_activation() is False


@pytest.mark.parametrize("flag", ["refunded", "chargebacked", "disputed"])
def test_activate_refunded_or_disputed_purchase_is_refused(flag):
    payload = {"success": True, "uses": 1, "purchase": {flag: True}}
    with patch.object(license_mod.requests, "post", return_value=_fake_response(payload)):
        with pytest.raises(license_mod.LicenseError, match="refunded or disputed"):
            license_mod.activate("FA4E0003-0000ABCD-1111EEEE-2222FFFF")

    assert license_mod.has_valid_local_activation() is False


def test_activate_calls_gumroad_once_with_increment_true():
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": True, "uses": 1})) as post:
        license_mod.activate("FA4E0004-0000ABCD-1111EEEE-2222FFFF")

    assert post.call_count == 1
    sent = post.call_args.kwargs["data"]
    assert sent["increment_uses_count"] == "true"
    assert sent["product_id"] == license_mod.GUMROAD_PRODUCT_ID


def test_activate_invalid_key_raises_clear_error():
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": False, "message": "That license does not exist."})):
        with pytest.raises(license_mod.LicenseError, match="does not exist"):
            license_mod.activate("NOT-A-REAL-KEY")


def test_activate_network_failure_raises_clear_error():
    with patch.object(license_mod.requests, "post", side_effect=license_mod.requests.RequestException("boom")):
        with pytest.raises(license_mod.LicenseError, match="internet"):
            license_mod.activate("ANY-KEY")


def test_ensure_licensed_skips_network_when_local_record_matches():
    with patch.object(license_mod.requests, "post", return_value=_fake_response({"success": True, "uses": 1})):
        license_mod.activate("FA4E0005-0000ABCD-1111EEEE-2222FFFF")

    with patch.object(license_mod.requests, "post", side_effect=AssertionError("should not call network")):
        assert license_mod.ensure_licensed() is True


def test_local_record_with_wrong_fingerprint_is_not_trusted(monkeypatch):
    # Simulates the activation file existing but not matching this machine
    # (e.g. copied from another PC).
    record = {"license_key": "SOME-KEY", "fingerprint": "not-this-machines-fingerprint"}
    (license_mod.app_data_dir() / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(record))
    assert license_mod.has_valid_local_activation() is False


def test_empty_license_key_rejected_before_network_call():
    with patch.object(license_mod.requests, "post", side_effect=AssertionError("should not call network")):
        with pytest.raises(license_mod.LicenseError, match="enter your license key"):
            license_mod.verify_license_online("")


def test_no_hardcoded_bypass_key_exists():
    # Every key, including the old owner key, must go through Gumroad.
    assert not hasattr(license_mod, "OWNER_OVERRIDE_KEY")


def test_every_key_goes_through_gumroad():
    with patch.object(license_mod.requests, "post",
                       return_value=_fake_response({"success": False, "message": "no"})) as post:
        with pytest.raises(license_mod.LicenseError):
            license_mod.activate("ANY-KEY-AT-ALL")
    assert post.call_count == 1
    assert license_mod.has_valid_local_activation() is False


# --- the online check can never hang the window --------------------------------

def test_request_is_sent_with_connect_and_read_timeouts():
    with patch.object(license_mod.requests, "post",
                      return_value=_fake_response({"success": True, "uses": 1})) as post:
        license_mod.verify_license_online("KEY")
    assert post.call_args.kwargs["timeout"] == (license_mod.NET_CONNECT_TIMEOUT_S, license_mod.NET_READ_TIMEOUT_S)


def test_dead_network_is_cut_off_by_the_hard_timeout(monkeypatch):
    import threading
    import time

    release = threading.Event()

    def hangs_forever(*args, **kwargs):
        release.wait(30)  # a connection that never answers and never fails

    monkeypatch.setattr(license_mod.requests, "post", hangs_forever)
    monkeypatch.setattr(license_mod, "NET_HARD_TIMEOUT_S", 0.3)
    started = time.monotonic()
    with pytest.raises(license_mod.LicenseError) as err:
        license_mod.activate("KEY")
    took = time.monotonic() - started
    release.set()
    assert took < 3, f"the check held on for {took:.1f} s"
    assert "internet" in str(err.value)
    assert not license_mod.has_valid_local_activation()  # nothing was saved


def test_hard_timeout_is_a_sane_number():
    assert 5 <= license_mod.NET_HARD_TIMEOUT_S <= 30
