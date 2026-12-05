from app.gui.dnd_utils import parse_dnd_paths


def test_parse_single_simple_path():
    assert parse_dnd_paths("C:/Users/me/photo.jpg") == ["C:/Users/me/photo.jpg"]


def test_parse_multiple_simple_paths():
    data = "C:/Users/me/a.jpg C:/Users/me/b.jpg C:/Users/me/c.jpg"
    assert parse_dnd_paths(data) == ["C:/Users/me/a.jpg", "C:/Users/me/b.jpg", "C:/Users/me/c.jpg"]


def test_parse_path_with_spaces_in_braces():
    data = "{C:/Users/me/My Photos/pic.jpg}"
    assert parse_dnd_paths(data) == ["C:/Users/me/My Photos/pic.jpg"]


def test_parse_mixed_braced_and_plain_paths():
    data = "{C:/Users/me/My Photos/pic.jpg} C:/Users/me/plain.jpg {C:/another dir/vid.mp4}"
    assert parse_dnd_paths(data) == [
        "C:/Users/me/My Photos/pic.jpg",
        "C:/Users/me/plain.jpg",
        "C:/another dir/vid.mp4",
    ]


def test_parse_empty_string():
    assert parse_dnd_paths("") == []
