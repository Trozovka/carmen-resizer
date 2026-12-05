"""Small saved choices of the user (Day or Night look). One JSON file in
the app's settings folder. A file that cannot be read or written is
never an error: the default is used."""
import json

SETTINGS_FILENAME = "settings.json"


def _file():
    from app import license as license_mod  # late: tests point app_data_dir at a temp folder
    return license_mod.app_data_dir() / SETTINGS_FILENAME


def load() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key: str, default=None):
    return load().get(key, default)


def put(key: str, value) -> None:
    data = load()
    data[key] = value
    try:
        _file().write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
