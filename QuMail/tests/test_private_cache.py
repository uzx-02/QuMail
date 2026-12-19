import email
import threading

import pytest
from cryptography.exceptions import InvalidTag
from core import private_cache as cache
from transport.imap_receiver import protected_candidate

OWNER = "alice@example.invalid"
ROWS = [{"id": "imap-27", "subject": "Subject-marker", "body": "Secret-marker",
         "senderEmail": "bob@example.invalid", "attachments": [
             {"name": "Filename-marker.pdf", "data": "QUJDREVGR0hJSktMTU5PUA=="}]}]


def test_cache_roundtrip_no_readable_markers(tmp_path):
    tmp_path = tmp_path / "cache"
    target = cache.save(tmp_path, OWNER, ROWS)
    first = target.read_bytes()
    for marker in ("Secret-marker", "Subject-marker", "Filename-marker", "QUJDREVGR0hJSktMTU5PUA==", "bob@example.invalid"):
        assert marker.encode() not in first
    assert cache.load(tmp_path, OWNER.upper()) == ROWS
    cache.save(tmp_path, OWNER, ROWS)
    assert first != target.read_bytes()
    only_file, = tmp_path.iterdir()
    assert only_file.samefile(target)


def test_reject_modified_ciphertext(tmp_path):
    target = cache.save(tmp_path, OWNER, ROWS)
    blob = bytearray(target.read_bytes())
    blob[-17] ^= 1
    target.write_bytes(blob)
    with pytest.raises(InvalidTag):
        cache.load(tmp_path, OWNER)


def test_wrong_account(tmp_path):
    import pywintypes
    first = cache.save(tmp_path, OWNER, ROWS)
    second = cache.save(tmp_path, "b@example.invalid", [])
    second.write_bytes(first.read_bytes())
    with pytest.raises((pywintypes.error, InvalidTag)):
        cache.load(tmp_path, "b@example.invalid")


def test_failed_replace_keeps_prior_snapshot(tmp_path, monkeypatch):
    tmp_path = tmp_path / "cache"
    cache.save(tmp_path, OWNER, ROWS)
    def fail(*args):
        raise OSError("disk unavailable")
    monkeypatch.setattr(cache.os, "replace", fail)
    with pytest.raises(OSError):
        cache.save(tmp_path, OWNER, [])
    assert cache.load(tmp_path, OWNER) == ROWS
    assert len(list(tmp_path.iterdir())) == 1


def test_bridge_ignores_legacy_json_and_avoids_overwriting_corruption(tmp_path, monkeypatch):
    import launch_react_desktop as app
    monkeypatch.setattr(app, "get_user_data_dir", lambda: tmp_path)
    api = app.QuMailJsApi.__new__(app.QuMailJsApi)
    api._inbox_lock = threading.RLock()
    api.account_email = OWNER
    api.vault_state = "UNLOCKED"
    legacy = tmp_path / "messages_cache_alice_example.invalid.json"
    legacy.write_text('[{"body":"stale"}]')
    assert api._load_persisted_messages() == []
    api.messages = ROWS
    api._save_persisted_messages()
    assert api._load_persisted_messages()[0]["body"] == ROWS[0]["body"]
    target, = tmp_path.glob("*.qmc")
    target.write_bytes(b"invalid")
    assert api._load_persisted_messages() == []
    api._save_persisted_messages()
    assert target.read_bytes() == b"invalid"
    assert legacy.read_text() == '[{"body":"stale"}]'


@pytest.mark.parametrize("fields,allowed", [
    ("Subject: Encrypted message\nContent-Type: text/plain", False),
    ("Content-Type: multipart/mixed", False),
    ("Content-Type: multipart/mixed\nX-QuMail-PQ-Payload: hybrid-v1", True),
    ('Content-Type: multipart/encrypted; protocol="application/pgp-encrypted"', True),
    ("Content-Type: multipart/alternative\nX-QuMail-Secure-Link: weblink-v1", True),
    ("Content-Type: text/plain\nX-QuMail-Secure-Link: weblink-v1", False),
])
def test_routing(fields, allowed):
    assert protected_candidate(email.message_from_string(fields + "\n\n")) == allowed
