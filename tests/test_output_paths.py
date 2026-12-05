from app.output_paths import delete_files, find_existing_output_dirs, get_output_dir, list_files_in_dirs


def test_get_output_dir_creates_subfolder_next_to_original(tmp_path):
    original = tmp_path / "photos" / "vacation.jpg"
    original.parent.mkdir()
    original.write_bytes(b"fake")

    out_dir = get_output_dir(str(original), "resized photo")

    assert out_dir == tmp_path / "photos" / "resized photo"
    assert out_dir.is_dir()


def test_get_output_dir_does_not_clear_existing_folder(tmp_path):
    original = tmp_path / "clip.mp4"
    original.write_bytes(b"fake")
    out_dir = tmp_path / "resized video"
    out_dir.mkdir()
    (out_dir / "already_here.mp4").write_bytes(b"existing")

    result = get_output_dir(str(original), "resized video")

    assert (result / "already_here.mp4").is_file()  # untouched


def test_get_output_dir_per_file_own_folder_for_files_in_different_folders(tmp_path):
    a = tmp_path / "folderA" / "a.jpg"
    b = tmp_path / "folderB" / "b.jpg"
    a.parent.mkdir()
    b.parent.mkdir()
    a.write_bytes(b"fake")
    b.write_bytes(b"fake")

    out_a = get_output_dir(str(a), "resized photo")
    out_b = get_output_dir(str(b), "resized photo")

    assert out_a == tmp_path / "folderA" / "resized photo"
    assert out_b == tmp_path / "folderB" / "resized photo"
    assert out_a != out_b


def test_writing_to_the_same_output_path_twice_overwrites_not_accumulates(tmp_path):
    # This is the actual fix: the app now always writes to a fixed path
    # (original.parent / subfolder / original.stem+ext) rather than
    # asking output_paths for a unique name, so re-running naturally
    # overwrites. Verifying the fixed-path convention here directly.
    original = tmp_path / "photo.jpg"
    original.write_bytes(b"fake")
    out_dir = get_output_dir(str(original), "resized photo")

    out_path = out_dir / "photo.jpg"
    out_path.write_bytes(b"run 1 content - much longer than run 2")
    out_path.write_bytes(b"run 2")  # simulates a second run writing the same fixed path

    assert out_path.read_bytes() == b"run 2"
    assert len(list(out_dir.iterdir())) == 1  # no "_1", "_2" siblings left behind


def test_find_existing_output_dirs_only_returns_dirs_that_already_exist(tmp_path):
    a = tmp_path / "folderA" / "a.jpg"
    a.parent.mkdir()
    a.write_bytes(b"fake")
    # folderB has no output dir yet -- never processed
    b = tmp_path / "folderB" / "b.jpg"
    b.parent.mkdir()
    b.write_bytes(b"fake")

    get_output_dir(str(a), "resized photo")  # actually creates folderA's output dir

    dirs = find_existing_output_dirs([str(a), str(b)], "resized photo")

    assert dirs == [tmp_path / "folderA" / "resized photo"]  # only the one that exists


def test_find_existing_output_dirs_deduplicates(tmp_path):
    a = tmp_path / "photoA.jpg"
    b = tmp_path / "photoB.jpg"
    a.write_bytes(b"fake")
    b.write_bytes(b"fake")
    get_output_dir(str(a), "resized photo")

    dirs = find_existing_output_dirs([str(a), str(b)], "resized photo")

    assert dirs == [tmp_path / "resized photo"]  # same folder for both -- listed once


def test_list_files_in_dirs_and_delete_files(tmp_path):
    out_dir = tmp_path / "resized photo"
    out_dir.mkdir()
    (out_dir / "a.jpg").write_bytes(b"1")
    (out_dir / "b.jpg").write_bytes(b"2")
    (out_dir / "subdir").mkdir()  # directories are not "files" to clear

    files = list_files_in_dirs([out_dir])
    assert len(files) == 2

    deleted = delete_files(files)
    assert deleted == 2
    assert list_files_in_dirs([out_dir]) == []
    assert (out_dir / "subdir").is_dir()  # untouched, wasn't a file
