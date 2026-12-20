import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.config import get_user_data_dir


def test_concurrent_profile_checks_use_independent_probes(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setenv("QUMAIL_DATA_DIR", str(profile))
    occupied = profile / f".write_probe_{os.getpid()}"
    occupied.write_bytes(b"in use")
    with ThreadPoolExecutor(max_workers=8) as pool:
        checks = [pool.submit(get_user_data_dir) for _ in range(64)]
        assert all(check.result() == profile.resolve() for check in checks)
    assert list(profile.iterdir()) == [occupied]
    assert occupied.read_bytes() == b"in use"


def test_unavailable_profile_still_fails_closed(tmp_path, monkeypatch):
    blocked = tmp_path / "not-a-directory"
    blocked.touch()
    monkeypatch.setenv("QUMAIL_DATA_DIR", str(blocked))
    with pytest.raises(RuntimeError, match="QuMail Test profile unavailable"):
        get_user_data_dir()
