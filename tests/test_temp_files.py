import os

from app.gui import temp_files


def test_register_then_unregister_leaves_nothing_to_clean(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(b"x")
    temp_files.register(str(p))
    temp_files.unregister(str(p))
    temp_files.cleanup_all()
    assert p.is_file()  # normal cleanup already happened elsewhere; sweep is a no-op


def test_cleanup_all_removes_leaked_registered_file(tmp_path):
    p = tmp_path / "leaked.jpg"
    p.write_bytes(b"x")
    temp_files.register(str(p))
    temp_files.cleanup_all()
    assert not p.is_file()


def test_cleanup_all_is_safe_when_file_already_gone(tmp_path):
    p = tmp_path / "already_gone.jpg"
    p.write_bytes(b"x")
    temp_files.register(str(p))
    os.remove(str(p))
    temp_files.cleanup_all()  # must not raise


def test_cleanup_all_clears_registry_so_it_does_not_repeat(tmp_path):
    p = tmp_path / "once.jpg"
    p.write_bytes(b"x")
    temp_files.register(str(p))
    temp_files.cleanup_all()
    p.write_bytes(b"x")  # recreate at the same path
    temp_files.cleanup_all()  # should NOT delete it again -- registry was cleared
    assert p.is_file()
