"""
Checks a small public version manifest for a newer release.

The build repo is private, so a shipped .exe can't safely query GitHub's
API for it -- private-repo endpoints need auth, and a token inside a
distributed program could be taken out and misused.
https://github.com/Trozovka/app-versions is a separate, small PUBLIC repo
whose versions.json this polls instead, keyed
by the program's name. Keep APP_VERSION (app/version.py) and that manifest's
"carmen-resizer" entry in sync on each release -- see that repo's README
for the (manual, not yet CI-automated) update steps. While the manifest
has no "carmen-resizer" entry yet, the entry of the old name is read.
"""
import sys

import requests

from app.version import APP_NAME, APP_VERSION

VERSIONS_MANIFEST_URL = "https://raw.githubusercontent.com/Trozovka/app-versions/main/versions.json"
MANIFEST_KEY = "carmen-resizer"
OLD_MANIFEST_KEY = "simple-photo-video-resizer"
# The Linux program asks only for its own entry ("carmen-resizer-linux"),
# so it never points to the Windows installer. While the file has no
# Linux entry there is no newer Linux version to tell about.
LINUX = sys.platform.startswith("linux")
LINUX_MANIFEST_KEY = MANIFEST_KEY + "-linux"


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
            headers={"User-Agent": f"{APP_NAME.replace(' ', '')}-App"},
        )
        response.raise_for_status()
        manifest = response.json()
        if LINUX:
            entry = manifest.get(LINUX_MANIFEST_KEY) or {"version": APP_VERSION, "url": ""}
        else:
            entry = manifest[MANIFEST_KEY] if MANIFEST_KEY in manifest else manifest[OLD_MANIFEST_KEY]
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
