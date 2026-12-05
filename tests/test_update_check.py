from unittest.mock import MagicMock, patch

from app import update_check


def _fake_response(payload):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def test_update_available_when_manifest_version_is_newer():
    manifest = {update_check.MANIFEST_KEY: {"version": "99.0.0", "url": "https://example.com/download"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result == {"status": "update_available", "latest_version": "99.0.0", "url": "https://example.com/download"}


def test_up_to_date_when_manifest_version_matches_current():
    manifest = {update_check.MANIFEST_KEY: {"version": update_check.APP_VERSION, "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "up_to_date"


def test_up_to_date_when_manifest_version_is_older():
    manifest = {update_check.MANIFEST_KEY: {"version": "0.0.1", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "up_to_date"


def test_network_failure_returns_error_status():
    with patch.object(update_check.requests, "get", side_effect=update_check.requests.RequestException("boom")):
        result = update_check.check_for_update()
    assert result == {"status": "error", "latest_version": None, "url": None}


def test_missing_manifest_key_returns_error_status():
    manifest = {"some-other-app": {"version": "1.0.0", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "error"


def test_malformed_version_string_in_manifest_returns_error_status():
    manifest = {update_check.MANIFEST_KEY: {"version": "not-a-version", "url": "https://example.com"}}
    with patch.object(update_check.requests, "get", return_value=_fake_response(manifest)):
        result = update_check.check_for_update()
    assert result["status"] == "error"
