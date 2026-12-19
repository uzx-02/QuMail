"""Contact continuity across manual, discovered and live directory keys."""
import base64
import threading
from email import message_from_bytes
from email.utils import formatdate
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import settings_operations
from core.cloud_directory import ContactPinningStore
from core.account_session import AccountView
from core.crypto_envelope.model import Budget, Draft
from core.directory_client import DirectoryClient
from core.identity_service import IdentityService
from core.vault.types import BoundaryError, Code, EmailAddress, Trust
from launch_react_desktop import QuMailJsApi
from mailbox_client.workflows import Workflows
from tests.test_cryptographic_roundtrip import crypto_env


@pytest.mark.parametrize("path", ["vault", "identity", "enterprise", "settings", "workflow"])
def test_changed_contact_rejected(crypto_env, tmp_path, path):
    vault = crypto_env["vault"]
    ctx, _, _ = crypto_env["alice"]
    address = crypto_env["bob"][2]
    before = vault._read(ctx)["contacts"][address]
    replacement = vault.provider.call("generate", address=address)
    public = bytes(replacement["public"])
    assert before["fingerprint"] != replacement["fingerprint"]
    key = SimpleNamespace(public_key_bytes=public, fingerprint=replacement["fingerprint"])
    discovery = Mock()
    discovery.discover.return_value = SimpleNamespace(ok=True, key=key)
    discovery.get_cached.return_value = key
    discovery.enterprise.is_certified_by_enterprise.return_value = True
    service = IdentityService(vault.path, vault.provider, vault.store)
    service.vault = vault
    owner = next(AccountView(*row) for row in vault.summaries() if row[0] == ctx)
    service.session.install((owner,), owner)

    if path == "settings":
        cert = tmp_path / "new.asc"
        cert.write_bytes(public)
        req = settings_operations.Request("import", vault.path, vault.ident, service.session.begin(),
                                          owner, (address, cert))
        result = settings_operations.execute(req, service.session, vault.store, vault.provider, None)
        assert result.state == "failed"
        assert result.error == Code.KEY_CHANGED
    else:
        with pytest.raises(BoundaryError) as warning:
            if path == "vault":
                vault.import_contact(ctx, EmailAddress(address), public)
            elif path == "identity":
                service.import_certificate(address, public)
            elif path == "enterprise":
                service.discover_and_import_contact(address, discovery)
            else:
                access = crypto_env["access"]
                wf = Workflows(vault, access, crypto_env["p_m5"], discovery=discovery)
                lease = access.select(ctx)
                wf.recipients(lease, Draft((address,), (), "Subject", "Message"),
                              Budget(lease.cancelled, time.monotonic() + 30))
        assert warning.value.code == Code.KEY_CHANGED
    discovery.enterprise.is_certified_by_enterprise.assert_not_called()
    assert vault._read(ctx)["contacts"][address] == before


@pytest.mark.parametrize("operation", ["register", "direct", "lookup"])
def test_directory_pin_is_immutable(tmp_path, operation):
    server = Mock()
    client = DirectoryClient(vault_path=tmp_path / "directory.sqlite", mock_service=server)
    address = "bob@example.invalid"
    client._pin_key(address, "old", 1, "original")
    before = client._get_pinned_key(address)
    if operation == "lookup":
        server.lookup.return_value = dict(fingerprint="new", generation=2, certificate_armor="replacement")
        result = client.lookup(address, enterprise_trusted_domains=["example.invalid"])
        assert result.trust_status == "ALERT"
        assert "SUBSTITUTION" in result.status_reason
    else:
        with pytest.raises(BoundaryError) as warning:
            if operation == "register":
                client.register(address.upper(), "replacement", "new")
            else:
                client._pin_key(address, "new", 2, "replacement")
        assert warning.value.code == Code.KEY_CHANGED
        server.issue_challenge.assert_not_called()
    assert client._get_pinned_key(address) == before


@pytest.fixture
def desktop(monkeypatch):
    api = QuMailJsApi()
    monkeypatch.setattr(api, "_register_pq_key_to_directory", lambda *args: None)
    api.loginAccount("alice@qumail.sec", "Alice")
    assert api._ensure_account_session(api.account_email)
    monkeypatch.setattr(api, "_ensure_directory_session", lambda client: None)
    return api


def test_changed_bundle_with_same_fingerprint_is_not_verified():
    store = ContactPinningStore()
    device = {"device_id": "first", "fingerprint": "same", "public_key_bundle": {"raw_public_base64": "old"}}
    assert store.check_and_update_device_set("bob@example.invalid", [device])[0]
    before = store.store_path.read_bytes()
    replacement = dict(device, public_key_bundle={"raw_public_base64": "new"})
    verified, warning = store.check_and_update_device_set("bob@example.invalid", [replacement])
    assert not verified
    assert "key changed" in warning
    assert store.store_path.read_bytes() == before


def directory_response(api, monkeypatch, public):
    client = Mock()
    client.lookup.return_value = {"found": True, "verified": True, "devices": [{
        "public_key_bundle": {"raw_public_base64": base64.b64encode(public).decode()},
    }]}
    monkeypatch.setattr(api, "_directory_client_for_active_account", lambda: client)
    return client


def test_outgoing_changed_directory_key_blocks_dispatch(desktop, enrolled_test_recipient, monkeypatch):
    api = desktop
    enrolled_test_recipient(api)
    vault = api.vault_service.vault
    email = "bob@qumail.sec"
    before = vault._read(api.active_context)["contacts"][email]
    new = vault.provider.call("generate", address=email)
    directory_response(api, monkeypatch, bytes(new["public"]))
    confirm = Mock(return_value=False)
    monkeypatch.setattr(api, "_confirm_key_change", confirm)
    smtp = Mock()
    monkeypatch.setattr("transport.smtp_sender.send_email", smtp)
    result = api.sendMessage({"recipients": [email], "subject": "Subject", "body": "Private", "securityMode": "pq"})
    assert result["success"] is False
    assert result["code"] == "KEY_CHANGED"
    assert "key changed" in result["message"].lower()
    confirm.assert_called_once()
    smtp.assert_not_called()
    assert vault._read(api.active_context)["contacts"][email] == before


def test_local_fallback_rejects_previously_changed_contact(desktop, enrolled_test_recipient, monkeypatch):
    api = desktop
    root = enrolled_test_recipient(api)
    vault = api.vault_service.vault
    email = "bob@qumail.sec"
    replacement = vault.provider.call("generate", address=email)
    # Simulate a historical blocked contact and an unavailable directory.
    with vault.transaction(api.active_context) as data:
        data["contacts"][email]["state"] = Trust.CHANGED.value
    client = directory_response(api, monkeypatch, bytes(replacement["public"]))
    client.lookup.side_effect = OSError("offline")
    calls = Mock(wraps=vault.provider.call)
    monkeypatch.setattr(vault.provider, "call", calls)
    result = api.sendMessage({"recipients": [email], "subject": "Subject", "body": "Private", "securityMode": "pq"})
    assert result["success"] is False
    assert result["code"] == "KEY_CHANGED"
    assert "changed key" in result["message"]
    assert vault._read(api.active_context)["contacts"][email]["fingerprint"] == root.fingerprint
    assert not any(c.args[0] == "generate" for c in calls.call_args_list)


@pytest.mark.parametrize("email", ["unknown@qumail.sec", "user@company.internal", "peer@company.local",
                                   "user@test.example", "ordinary@gmail.com"])
def test_no_generated_recipients_even_under_pytest(desktop, monkeypatch, email):
    api = desktop
    provider = api.vault_service.vault.provider
    client = Mock()
    client.lookup.return_value = {"found": False, "devices": []}
    monkeypatch.setattr(api, "_directory_client_for_active_account", lambda: client)
    calls = Mock(wraps=provider.call)
    monkeypatch.setattr(provider, "call", calls)
    result = api.sendMessage({"recipients": [email], "subject": "Subject", "body": "Private", "securityMode": "pq"})
    assert result["success"] is False
    assert result["code"] == "UNREGISTERED_RECIPIENTS"
    assert email in result["message"]
    assert not any(c.args[0] == "generate" for c in calls.call_args_list)
    assert email not in api.vault_service.vault._read(api.active_context)["contacts"]


@pytest.mark.parametrize("blocked_by_directory", [True, False])
def test_changed_sender_never_displays_verified(desktop, enrolled_test_recipient, monkeypatch,
                                               blocked_by_directory):
    from core.crypto_envelope import mime
    from core.crypto_envelope.provider import Provider
    from core.provider_resolver import resolve_provider
    from transport.imap_receiver import InboxMessage

    api = desktop
    enrolled_test_recipient(api)
    vault, ctx = api.vault_service.vault, api.active_context
    sender = "bob@qumail.sec"
    before = vault._read(ctx)["contacts"][sender]
    peer = vault.provider.call("generate", address=sender)
    client = directory_response(api, monkeypatch, bytes(peer["public"]))
    if blocked_by_directory:
        client.lookup.return_value = {"found": True, "verified": False, "devices": [], "warning": "key changed"}
    draft = Draft((api.account_email,), (), "Subject", "Private")
    ident, date = "<replacement@qumail.sec>", formatdate(usegmt=True)
    inner = mime.build_inner(sender, draft, ident, date)
    provider = Provider(resolve_provider("qumail-crypto-provider"))
    sealed = provider.call("seal", Budget(threading.Event(), time.monotonic() + 30),
                           certificate=bytes(peer["secret"]),
                           recipients=[vault.export_public(ctx, api.active_key_handle)], data=inner)
    wire = mime.build_outer(sender, draft, ident, date, sealed["data"])
    item = InboxMessage("902", "Subject", sender, date, message_from_bytes(wire))
    row = api._process_inbox_items([item])[0]
    assert row["indicator"]["badgeLevel"] == "ALERT"
    assert "key changed" in row["indicator"]["headline"].lower()
    assert "Private" not in row["body"]
    assert vault._read(ctx)["contacts"][sender] == before


def test_explicit_approval_is_bound_to_displayed_vault_keys(crypto_env):
    vault = crypto_env["vault"]
    ctx = crypto_env["alice"][0]
    address = EmailAddress(crypto_env["bob"][2])
    old = vault._read(ctx)["contacts"][address.value]
    new = vault.provider.call("generate", address=address.value)
    confirm = Mock(return_value=True)
    vault.import_contact(ctx, address, bytes(new["public"]), confirm_change=confirm)
    prompt = confirm.call_args.args[0]
    assert old["fingerprint"] in prompt and new["fingerprint"] in prompt
    changed = vault._read(ctx)["contacts"][address.value]
    assert changed["fingerprint"] == new["fingerprint"]
    assert changed["state"] == Trust.UNVERIFIED.value


@pytest.mark.parametrize("failure", [None, RuntimeError("directory error"), TimeoutError()])
def test_pinned_directory_outage_blocks_automatic_delivery(desktop, monkeypatch, failure):
    email = "pinned@example.invalid"
    store = ContactPinningStore()
    assert store.check_and_update_device_set(email, [{"device_id": "a", "fingerprint": "b"}])[0]
    client = Mock()
    client.lookup.side_effect = failure
    client.lookup.return_value = {"found": False, "devices": []}
    monkeypatch.setattr(desktop, "_directory_client_for_active_account", lambda: client)
    smtp = Mock()
    monkeypatch.setattr("transport.smtp_sender.send_email", smtp)
    draft = {"recipients": [email], "subject": "test", "body": "private"}
    assert desktop.checkRecipient(email)["warning"]
    result = desktop.sendMessage(draft)
    assert result["code"] == "PIN_UNAVAILABLE"
    assert not result["success"]
    for mode in ("standard", "weblink"):
        assert desktop.sendMessage(dict(draft, securityMode=mode))["code"] == "MODE_REQUIRED"
    smtp.assert_not_called()
    assert store.has_pin(email)
