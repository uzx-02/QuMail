"""Gmail History desktop tests. Never send or fetch real mail."""
import base64
from email import message_from_bytes
from email.message import EmailMessage
import threading
import pytest

from transport import gmail_history as gh
from core import private_cache


def invitation():
    m = EmailMessage()
    m["From"] = "alice@example.invalid"
    m["Subject"] = "[QuMail Secure Link] Test"
    m["X-QuMail-Secure-Link"] = "weblink-v1"
    m.set_content("protected invitation")
    m.add_alternative("<p>Test</p>", subtype="html")
    return m.as_bytes()


class Service:
    def __init__(self):
        self.calls = []
        self.labels = {"a": ["INBOX", "UNREAD", "STARRED"], "b": ["INBOX"]}
        self.mail = {"a": invitation(), "b": b"Subject: Encrypted message\r\nContent-Type: text/plain\r\n\r\nprivate ordinary body"}
        self.events = []

    def get(self, path, **q):
        self.calls.append((path, q))
        if path == "profile":
            return {"historyId": "1"}
        if path == "history":
            event = self.events.pop(0) if self.events else {"historyId": q["startHistoryId"]}
            if isinstance(event, Exception):
                raise event
            return event
        if path == "messages":
            return {"messages": [{"id": uid} for uid, labels in self.labels.items() if q["labelIds"] in labels]}
        uid = path.split("/")[1]
        if uid not in self.mail:
            raise gh.Missing()
        result = {"id": uid, "labelIds": self.labels[uid]}
        if q["format"] == "metadata":
            assert q["metadataHeaders"] == gh.HEADERS
            assert "snippet" not in q["fields"]
            msg = message_from_bytes(self.mail[uid])
            result["payload"] = {"headers": [{"name": k, "value": msg[k]} for k in gh.HEADERS if k in msg]}
        if q["format"] == "raw":
            assert uid != "b", "retrieved ordinary body"
            result["raw"] = base64.urlsafe_b64encode(self.mail[uid]).decode().rstrip("=")
        return result

    def raws(self):
        return [p for p, q in self.calls if q.get("format") == "raw"]


def event(uid, cursor="2"):
    return {"historyId": cursor, "history": [{"id": cursor, "messages": [{"id": uid}]}]}


def test_baseline_deduplicates_labels_and_filters_ordinary():
    api = Service()
    items, state = gh.prepare(api, {}, [], 50, "cert")
    assert api.raws() == ["messages/a"]
    assert len(items) == 1 and items[0].starred and not items[0].seen
    assert list(state["labels"]) == ["a"]
    assert state["ids"] == ["a"] and len(state["excluded"][0]) == 64
    api.calls.clear()
    assert gh.prepare(api, state, [{"id": "gmail-a"}], 50, "cert") is None
    assert [p for p, q in api.calls] == ["history"]


def test_pagination_change_flags_delete_and_arrival():
    api = Service()
    _, state = gh.prepare(api, {}, [], 50, "cert")
    api.calls.clear()
    api.events = [dict(event("a"), nextPageToken="second"), event("c", "3")]
    api.labels["a"] = ["SENT"]
    api.labels["c"] = ["INBOX"]
    api.mail["c"] = invitation()
    items, updated = gh.prepare(api, state, [{"id":"gmail-a"}], 50, "cert")
    assert api.calls[1][1]["pageToken"] == "second" and updated["cursor"] == "3"
    assert api.raws() == ["messages/c"]
    old = next(i for i in items if i.uid == "a")
    assert old.seen and not old.starred and old.cached_row["folder"] == "sent"
    del api.labels["a"]
    api.events = [event("a", "4")]
    items, _ = gh.prepare(api, updated, [{"id":"gmail-a"}, {"id":"gmail-c"}], 50, "cert")
    assert [i.uid for i in items] == ["c"]


def test_arrival_during_baseline():
    api = Service()
    original = api.get
    def get(path, **kwargs):
        if path == "history":
            api.labels["c"] = ["INBOX"]
            api.mail["c"] = invitation()
            return event("c")
        return original(path, **kwargs)
    api.get = get
    rows, state = gh.prepare(api, {}, [], 50, "cert")
    assert {m.uid for m in rows} == {"a", "c"} and state["cursor"] == "2"


def test_expired_cursor_rebuild_and_identity_invalidation():
    api = Service()
    _, state = gh.prepare(api, {}, [], 50, "cert")
    api.events = [gh.Missing()]
    _, new = gh.prepare(api, state, [{"id":"gmail-a"}], 50, "cert")
    gh.prepare(api, new, [{"id":"gmail-a"}], 50, "changed")
    assert api.raws() == ["messages/a"] * 3


def test_alert_retry_does_not_claim_verified():
    api = Service()
    _, state = gh.prepare(api, {}, [], 50, "cert")
    rows = [{"id":"gmail-a","indicator":{"badgeLevel":"ALERT","headline":"Signature Mismatch"}}]
    gh.record_failures(state, rows, 0)
    assert gh.prepare(api, state, rows, 50, "cert", now=100) is None
    assert rows[0]["indicator"]["badgeLevel"] == "ALERT"
    items, _ = gh.prepare(api, state, rows, 50, "cert", now=1801)
    assert items[0].cached_row is None and len(api.raws()) == 2


def test_history_error_does_not_advance():
    api = Service()
    _, state = gh.prepare(api, {}, [], 50, "cert")
    api.events = [dict(event("a"), nextPageToken="p"), RuntimeError("offline")]
    with pytest.raises(RuntimeError):
        gh.prepare(api, state, [{"id":"gmail-a"}], 50, "cert")
    assert state["cursor"] == "1"


def desktop():
    from launch_react_desktop import QuMailJsApi
    app = QuMailJsApi.__new__(QuMailJsApi)
    app._session_lock = threading.RLock()
    app._inbox_lock = threading.RLock()
    app._staged_lock = threading.Lock()
    app._staged_raw_inbox = []
    app._session_generation = 1
    app._pending_flag_updates = {}
    app.vault_state = app.session_state = 'ACTIVE'
    app.account_email = 'a@gmail.com'
    app.messages = []
    return app


def test_restart_failed_commit_and_account_isolation(monkeypatch):
    monkeypatch.setenv("QUMAIL_TEST_GMAIL_HISTORY", "1")
    api = Service()
    monkeypatch.setattr(gh, "Gmail", lambda email: api)
    app = desktop()
    assert [m["id"] for m in app.fetchInbox()] == ["gmail-a"]
    restarted = desktop()
    restarted.messages = restarted._load_persisted_messages()
    api.calls.clear()
    assert restarted.fetchInbox()[0]["body"].strip() == "protected invitation"
    assert [p for p, q in api.calls] == ["history"]
    api.events = [event("a")]
    api.labels["a"] = ["INBOX"]
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("disk full")
        patch.setattr(private_cache, "save", fail)
        assert restarted.fetchInbox()[0]["starred"]
        assert restarted._gmail_snapshot[1]["cursor"] == "1"
    assert desktop()._load_persisted_messages()[0]["starred"]
    assert desktop()._load_persisted_messages("other@gmail.com") == []


def test_guard_against_stale_session(monkeypatch):
    app = desktop()
    api = Service()
    get = api.get
    def switch(path, **kwargs):
        if path == "history":
            app._advance_session_generation()
        return get(path, **kwargs)
    api.get = switch
    monkeypatch.setattr(gh, "Gmail", lambda email: api)
    assert app._refresh_gmail((1, app.account_email, 50)) == []
    assert app._gmail_snapshot is None


def test_real_pq_roundtrip_via_history(monkeypatch, enrolled_test_recipient):
    from launch_react_desktop import QuMailJsApi
    service = Service()
    sent = []
    monkeypatch.setattr("transport.smtp_sender.send_email", lambda s,r,m:sent.append(m))
    app = QuMailJsApi()
    app.loginAccount("alice@qumail.sec", "Alice", "QuMail Security")
    enrolled_test_recipient(app)
    payload = b"abc12345" * 1310720
    result = app.sendMessage({"recipients":["bob@qumail.sec"], "subject":"Private",
        "body":"native round trip", "securityMode":"pq", "attachments":[
        {"name":"large.bin","size":len(payload),"data":base64.b64encode(payload).decode()}]})
    assert result["success"]
    service.mail["a"] = sent[0].as_bytes()
    monkeypatch.setattr(gh, "Gmail", lambda email: service)
    scope = (*app._capture_session_owner(), 50)
    rows = app._refresh_gmail(scope)
    row = next(m for m in rows if m["id"] == "gmail-a")
    assert row["indicator"]["badgeLevel"] == "SECURE" and row["body"].strip() == "native round trip"
    assert base64.b64decode(row["attachments"][0]["data"]) == payload
    app._refresh_gmail(scope)
    assert service.raws() == ["messages/a"]


def test_switch_and_local_work(monkeypatch):
    app = desktop()
    monkeypatch.delenv("QUMAIL_TEST_GMAIL_HISTORY", raising=False)
    assert not gh.enabled(app.account_email)
    monkeypatch.setenv("QUMAIL_TEST_GMAIL_HISTORY", "1")
    assert not gh.enabled("test@yahoo.com")
    rows = [dict(id=key, folder=folder, senderEmail=app.account_email)
            for key, folder in [("draft-1", "drafts"), ("outbox-2", "outbox"), ("imap-3", "inbox")]]
    monkeypatch.setattr(private_cache, "load", lambda path, owner: [] if path.name == "history-v1" else rows)
    assert [r["id"] for r in app._load_persisted_messages()] == ["draft-1", "outbox-2"]
    monkeypatch.setenv("QUMAIL_TEST_GMAIL_HISTORY", "0")
    assert not gh.enabled(app.account_email)


def test_label_scope():
    api = gh.Gmail.__new__(gh.Gmail)
    calls = []
    api.request = lambda *args, **kwargs: calls.append((args, kwargs["json"]))
    api.modify("a", ["STARRED"], ["UNREAD"])
    with pytest.raises(ValueError):
        api.modify("a", ["TRASH"], [])
    assert calls == [(("POST", "messages/a/modify"), {"addLabelIds": ["STARRED"], "removeLabelIds": ["UNREAD"]})]
