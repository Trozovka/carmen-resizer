"""
Checks a small public version manifest for a newer release.

This repo is private/closed-source, so a shipped .exe can't safely query
GitHub's API directly for its own latest release -- private-repo endpoints
need auth, and embedding a token in a distributed binary would let anyone
extract and misuse it. https://github.com/Trozovka/app-versions is a
separate, small PUBLIC repo whose versions.json this polls instead, keyed
by this repo's name. Keep APP_VERSION (app/version.py) and that manifest's
"simple-photo-video-resizer" entry in sync on each release -- see that
repo's README for the (manual, not yet CI-automated) update steps.
"""
import requests

from app.version import APP_NAME, APP_VERSION

VERSIONS_MANIFEST_URL = "https://raw.githubusercontent.com/Trozovka/app-versions/main/versions.json"
MANIFEST_KEY = "simple-photo-video-resizer"


def _parse_version(text: str) -> tuple[int, ...] | None:
    try:
        return tuple(int(part) for part in text.strip().split("."))
    except (ValueError, AttributeError):
        return None


def check_for_update(timeout: int = 10) -> dict:
    """Single on-demand check -- never called on a timer.

    Returns {"status": "up_to_date" | "update_available" | "error",
             "latest_version": str | None, "url": str | None}.
    """
    try:
        response = requests.get(
            VERSIONS_MANIFEST_URL,
            timeout=timeout,
            headers={"User-Agent": f"{APP_NAME.replace(' ', '').replace('&', 'And')}-App"},
        )
        response.raise_for_status()
        entry = response.json()[MANIFEST_KEY]
        latest_version = entry["version"]
        url = entry["url"]
        latest = _parse_version(latest_version)
        if latest is None:
            raise ValueError(f"Unparseable version in manifest: {latest_version!r}")
    except Exception:
        return {"status": "error", "latest_version": None, "url": None}

    current = _parse_version(APP_VERSION)
    if current is not None and latest > current:
        return {"status": "update_available", "latest_version": latest_version, "url": url}
    return {"status": "up_to_date", "latest_version": latest_version, "url": url}
