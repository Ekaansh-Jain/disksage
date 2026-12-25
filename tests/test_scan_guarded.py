"""macOS asks before an app may open these. epura has no business in there."""

import os

import pytest

from epura import scan


@pytest.fixture
def opened(monkeypatch):
    seen = []
    real = os.scandir

    def scandir(path="."):
        seen.append(os.fspath(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    return seen


@pytest.mark.parametrize("guarded", [
    "Pictures/Photos Library.photoslibrary",
    "Pictures/Photo Booth Library",
    "Music/Old.musiclibrary",
    "Music/Music",
    "Music/iTunes",
    "Movies/TV",
    "Library/Photos",
    "Library/Caches/com.apple.Music",
    "Library/Application Support/AddressBook",
])
def test_guarded_libraries_are_never_opened(tmp_path, opened, guarded):
    inside = tmp_path / guarded
    inside.mkdir(parents=True)
    (inside / "private.db").write_bytes(b"x" * 50_000)
    beside = inside.parent / "mine.bin"
    beside.write_bytes(b"x" * 20_000)

    size = scan.dir_size(str(tmp_path))

    assert 20_000 <= size < 50_000
    assert not [p for p in opened if p.startswith(str(inside))]
    assert scan.dir_size(str(inside)) == 0


def test_a_folder_that_only_shares_the_name_is_measured(tmp_path):
    for name in ("Projects/AddressBook", "Projects/my-library", "Music/Sessions", "Movies/Trip"):
        folder = tmp_path / name
        folder.mkdir(parents=True)
        (folder / "a.bin").write_bytes(b"x" * 30_000)
    assert scan.dir_size(str(tmp_path)) >= 120_000
