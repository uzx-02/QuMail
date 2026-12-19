"""Opt-in desktop Gmail transport. Only fetch raw MIME after header screening."""
import base64
import hashlib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import Message

import requests

from transport.imap_receiver import _parse_raw_message, protected_candidate

BASE = "https://gmail.googleapis.com/gmail/v1/users/me/"
HEADERS = ["Content-Type", "X-QuMail-PQ-Payload", "X-QuMail-Secure-Link"]
LABELS = ("INBOX", "SENT", "SPAM", "STARRED")


def enabled(account):
    if os.environ.get("QUMAIL_TEST_GMAIL_HISTORY") != "1":
        return False
    if not account.lower().endswith(("@gmail.com", "@googlemail.com")):
        return False
    from transport.custom_mailbox import load_custom_account
    return not load_custom_account(account)


class Missing(Exception):
    pass


class Gmail:
    def __init__(self, account):
        from transport.oauth2_gmail import get_access_token
        self.local = threading.local()
        self.token = get_access_token(account, interactive=False)
        profile = self.get("profile", fields="emailAddress")
        if profile.get("emailAddress", "").strip().lower() != account:
            raise RuntimeError("Gmail account mismatch")

    def request(self, method, path, **kwargs):
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        try:
            res = self.local.session.request(method, BASE + path, timeout=(5, 30),
                headers={"Authorization": "Bearer " + self.token}, allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise RuntimeError("Gmail network timeout or connection error") from None
        if res.status_code == 404:
            raise Missing()
        if res.status_code != 200:
            raise RuntimeError("Gmail API status %d" % res.status_code)
        return res.json()

    def get(self, path, **query):
        return self.request("GET", path, params=query)

    def modify(self, uid, add, remove):
        _id(uid)
        if not set(add + remove) <= {"UNREAD", "STARRED", "INBOX", "SPAM"}:
            raise ValueError("Unexpected label")
        self.request("POST", "messages/" + uid + "/modify",
                     params={"fields": "id"}, json={"addLabelIds": add, "removeLabelIds": remove})


def _id(uid):
    if not isinstance(uid, str) or not re.fullmatch("[a-zA-Z0-9_-]+", uid):
        raise ValueError("Invalid message identifier")
    return uid


def _cursor(value):
    if not isinstance(value, str) or not value.isdecimal():
        raise ValueError("Invalid history cursor")
    return value


def _changes(api, cursor):
    changed, pages = set(), set()
    token = None
    while True:
        result = api.get("history", startHistoryId=_cursor(cursor), pageToken=token,
                         fields="history(id,messages(id)),historyId,nextPageToken")
        for event in result.get("history", []):
            if not event.get("messages"):
                raise ValueError("Incomplete change record")
            changed.update(_id(m["id"]) for m in event["messages"])
        token = result.get("nextPageToken")
        if not token:
            return _cursor(result["historyId"]), changed
        if token in pages:
            raise ValueError("Repeated history page")
        pages.add(token)


def _window(api, limit):
    ordered = {}
    for label, count in zip(LABELS, (limit, 20, 10, 10)):
        page = api.get("messages", labelIds=label, maxResults=count,
                       includeSpamTrash="true", fields="messages(id),resultSizeEstimate")
        if "messages" not in page and page.get("resultSizeEstimate") != 0:
            raise ValueError("Incomplete Gmail listing")
        for item in page.get("messages", []):
            ordered[_id(item["id"])] = None
    return list(ordered)


def _inspect(api, uid, known):
    query = (dict(format="minimal", fields="id,labelIds") if known else
             dict(format="metadata", fields="id,labelIds,payload(headers(name,value))",
                  metadataHeaders=HEADERS))
    try:
        result = api.get("messages/" + uid, **query)
    except Missing:
        return None
    if result.get("id") != uid:
        raise ValueError("Gmail identifier mismatch")
    if not known:
        msg = Message()
        for header in result.get("payload", {}).get("headers", []):
            if header["name"].lower() in {h.lower() for h in HEADERS}:
                msg[header["name"]] = header["value"]
        if not protected_candidate(msg):
            return None
    labels = result.get("labelIds", [])
    if "TRASH" in labels or "DRAFT" in labels or not set(labels).intersection(LABELS):
        return None
    return labels


def prepare(api, previous, rows, limit, identity, now=None):
    """Return a proposed snapshot. The caller commits only after processing succeeds."""
    now = time.time() if now is None else now
    prior = {row["id"][6:]: row for row in rows if row["id"].startswith("gmail-")}
    state = previous or {}
    baseline = (state.get("limit") != limit or state.get("identity") != identity
                or not state.get("cursor") or set(prior) != set(state.get("labels", {})))
    if not baseline:
        try:
            cursor, changed = _changes(api, state["cursor"])
        except Missing:
            baseline = True
    if baseline:
        # Capture first, then list. Changes during enumeration are replayed below.
        start = _cursor(api.get("profile", fields="historyId")["historyId"])
        ids = _window(api, limit)
        cursor, changed = _changes(api, start)
        prior = {}
        state = {}
    retry = state.get("retry", {})
    due = {uid for uid, stamp in retry.items() if stamp <= now}
    if not baseline and not changed and not due:
        return None
    if changed:
        # Reconcile bounded folder membership, including backfill after removals.
        ids = _window(api, limit)
    elif not baseline:
        ids = state["ids"]
    excluded = set(state.get("excluded", []))

    def tag(uid):
        return hashlib.sha256(uid.encode("ascii")).hexdigest()

    labels = dict(state.get("labels", {}))
    check = [uid for uid in ids if uid in changed or uid in due
             or (uid not in labels and tag(uid) not in excluded)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for uid, info in zip(check, pool.map(lambda u: _inspect(api, u, u in prior), check)):
            if info is None:
                labels.pop(uid, None)
            else:
                labels[uid] = info
    items, kept = [], {}
    for uid in ids:
        if uid not in labels:
            continue
        flags = labels[uid]
        folder = next(k.lower() for k in ("SPAM", "INBOX", "SENT", "STARRED") if k in flags)
        seen, star = "UNREAD" not in flags, "STARRED" in flags
        if uid in prior and uid not in due:
            from transport.imap_receiver import InboxMessage
            item = InboxMessage(uid, "", "", "", Message(), star, seen, folder,
                                cached_row=dict(prior[uid], folder=folder))
        else:
            try:
                result = api.get("messages/" + uid, format="raw", fields="id,raw")
            except Missing:
                continue
            if result["id"] != uid:
                raise ValueError("Gmail raw identifier mismatch")
            raw = base64.b64decode(result["raw"] + "===", altchars=b"-_")
            item = _parse_raw_message(uid, raw, starred=star, seen=seen, folder=folder)
            if not protected_candidate(item.message):
                raise ValueError("Gmail routing mismatch")
        items.append(item)
        kept[uid] = flags
    if baseline or changed:
        excluded = {tag(uid) for uid in ids if uid not in kept}
    return items, dict(cursor=cursor, ids=list(kept), excluded=sorted(excluded),
                       limit=limit, labels=kept, identity=identity,
                       retry={u: t for u, t in retry.items() if u in kept and u not in due})


def record_failures(state, rows, now):
    for row in rows:
        if row["id"].startswith("gmail-") and (row.get("indicator") or {}).get("badgeLevel") == "ALERT":
            # A retained warning is never promoted to verified. Retry transient failures sooner.
            delay = 1800 if row["indicator"].get("headline") == "Signature Mismatch" else 120
            state["retry"].setdefault(row["id"][6:], now + delay)
