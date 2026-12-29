import sys
import tomllib
from pathlib import Path

import pytest

from app import __version__
from scripts.run_server import mac_workspace, reserve_workspace


def test_app_version_matches_release():
    root = Path(__file__).resolve().parents[2]
    with (root / "pyproject.toml").open("rb") as stream:
        assert tomllib.load(stream)["project"]["version"] == __version__


@pytest.mark.skipif(sys.platform == "win32", reason="macOS user directory and flock")
def test_mac_data_survives_relaunch(tmp_path):
    home = tmp_path / "用户 Home"
    folder = mac_workspace(home)
    assert folder == home / "Library/Application Support/Resume Mass Apply"
    assert folder.stat().st_mode & 0o077 == 0
    original = folder / "data" / "resume_mass_apply.db"
    original.write_bytes(b"existing")
    assert mac_workspace(home) == folder
    assert original.read_bytes() == b"existing"


@pytest.mark.skipif(sys.platform == "win32", reason="macOS file locking")
def test_second_instance_cannot_use_same_database(tmp_path):
    with reserve_workspace(tmp_path):
        with pytest.raises(BlockingIOError):
            reserve_workspace(tmp_path)
    with reserve_workspace(tmp_path):
        pass
