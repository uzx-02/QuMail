"""Offline IMAP fixtures. No accounts, tokens or directory required."""
import threading

import pytest

from transport.imap_receiver import _sync_selected


class Mailbox:
    def __init__(self):
        self.ids = ['1', '2']
        self.epoch = b'3'
        self.flags = b''
        self.headers = []
        self.bodies = []
        self.ordinary = set()
        self.drop = False

    def response(self, key):
        assert key == 'UIDVALIDITY'
        return key, [self.epoch]

    def uid(self, action, query, spec):
        if action == 'SEARCH':
            return 'OK', [' '.join(self.ids).encode()]
        assert action == 'FETCH'
        out = []
        for uid in query.split(','):
            meta = b'1 (UID ' + uid.encode() + b' FLAGS (' + self.flags + b')'
            fields = (b'Content-Type: text/plain\r\n' if uid in self.ordinary else
                      b'Content-Type: multipart/alternative; boundary=link\r\nX-QuMail-Secure-Link: weblink-v1\r\n')
            if 'HEADER.FIELDS' in spec:
                self.headers.append(uid)
                assert 'SUBJECT' not in spec and 'FROM' not in spec
                out.append((meta, fields + b'\r\n'))
            elif 'BODY.PEEK[]' in spec:
                self.bodies.append(uid)
                out.append((meta, fields + b'From: a@example.invalid\r\nSubject: Test\r\n\r\nExample'))
            elif not self.drop:
                out.append(meta + b')')
        return 'OK', out


def sync(box, cache=None, owner='a', mailbox='INBOX'):
    return _sync_selected(box, owner, mailbox, 'inbox', 50, cache or {})


def test_warm_sync():
    box = Mailbox()
    box.ids = [str(i) for i in range(1, 51)]
    cold = sync(box)
    assert len(box.bodies) == 50
    box.bodies.clear()
    cache = {m.sync_key: {'id': m.uid} for m in cold}
    box.flags = b'\\Seen \\Flagged'
    warm = sync(box, cache)
    assert not box.bodies and all(m.seen and m.starred for m in warm)
    box.ids.append('51')
    delta = sync(box, cache)
    assert box.bodies == ['51']
    assert len(delta) == 50 and delta[0].uid == '51' and delta[-1].uid == '2'
    box.ids.clear()
    assert sync(box, cache) == []


@pytest.mark.parametrize('owner,mailbox,epoch', [
    ('b', 'INBOX', b'3'), ('a', 'Sent', b'3'), ('a', 'INBOX', b'4'), ('a', 'INBOX', None)])
def test_epoch_isolation(owner, mailbox, epoch):
    box = Mailbox()
    cache = {m.sync_key: {'id': m.uid} for m in sync(box)}
    box.epoch = epoch
    box.bodies.clear()
    assert all(m.cached_row is None for m in sync(box, cache, owner, mailbox))
    assert len(box.bodies) == 2


def test_partial_fetch_rejected():
    box = Mailbox()
    cache = {m.sync_key: {} for m in sync(box)}
    box.drop = True
    with pytest.raises(RuntimeError, match='Incomplete'):
        sync(box, cache)


def test_live_bridge(monkeypatch):
    from launch_react_desktop import QuMailJsApi
    api = QuMailJsApi.__new__(QuMailJsApi)
    api._session_lock = threading.RLock()
    api._inbox_lock = threading.RLock()
    api._staged_lock = threading.Lock()
    api._staged_raw_inbox = []
    api._session_generation = 1
    api._sync_index = {}
    api._sync_deadline = 0
    api._pending_flag_updates = {}
    api.vault_state = api.session_state = 'ACTIVE'
    api.account_email = 'a@example.invalid'
    api.messages = []
    saves = []
    api._save_persisted_messages = lambda: saves.append(1)
    box = Mailbox()
    def fetch(email, cache, **kwargs):
        return {'inbox': sync(box, cache)}
    monkeypatch.setattr('transport.imap_receiver.fetch_all_folders', fetch)
    assert len(api.fetchInbox()) == 2
    assert len(api.fetchInbox()) == 2
    assert len(box.bodies) == 2 and len(saves) == 1
    api._advance_session_generation()
    assert not api._sync_index
    assert len(api.fetchInbox()) == 2 and len(box.bodies) == 4
    box.ids.clear()
    assert api.fetchInbox() == []


def test_ordinary_uid_never_downloaded():
    box = Mailbox()
    box.ordinary.add("1")
    assert [m.uid for m in sync(box)] == ["2"]
    assert box.bodies == ["2"]
    box.ordinary.add("2")
    assert not sync(box)
    assert box.bodies == ["2"]

def test_skipped_ids_are_session_and_epoch_specific():
    box = Mailbox()
    box.ordinary = {'1', '2'}
    skipped = set()
    def read():
        return _sync_selected(box, 'a', 'INBOX', 'inbox', 50, {}, skipped=skipped)
    assert read() == read() == []
    assert len(box.headers) == 2 and not box.bodies
    box.ids.append('3')
    assert read()[0].uid == '3' and len(box.headers) == 3
    box.epoch = b'4'
    read()
    assert len(box.headers) == 6


def test_mailbox_view_keeps_bytes_for_native_save_only(tmp_path):
    from launch_react_desktop import QuMailJsApi
    import base64
    import json
    api = QuMailJsApi.__new__(QuMailJsApi)
    api._session_lock = threading.RLock()
    api._session_generation = 1
    api.account_email = 'a@example.invalid'
    api.vault_state = api.session_state = 'ACTIVE'
    data = b'abc' * 3495253
    att = {'name':'movie.mp4', 'size':len(data), 'data':base64.b64encode(data).decode()}
    api.messages = [{'id':'imap-3','folder':'inbox','attachments':[att]}]
    view = api.getMailboxView()
    assert len(json.dumps(view)) < 512
    assert 'data' not in view[0]['attachments'][0]
    file = view[0]['attachments'][0]
    path = tmp_path / 'file.mp4'
    class Window:
        def create_file_dialog(self, *args, **kwargs):
            return [str(path)]
    api.window = Window()
    assert api.saveAttachment(file)['success']
    assert path.read_bytes() == data
    api.window.create_file_dialog = lambda *a, **k: None
    assert not api.saveAttachment(file)['success']
    api._advance_session_generation()
    assert not api.saveAttachment(file)['success']
    api.vault_state = 'LOCKED'
    assert not api.getMailboxView()
    assert not api.saveAttachment(file)['success']
