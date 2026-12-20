"""First-run protocol and real HTTP request preparation, without network or account data."""
import json
import random
import secrets
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs

import pytest
import requests

from core import config, group_setup as group
from core.setup_bridge import SetupBridge
from transport import oauth2_gmail as gmail

CLIENT = "example-desktop.apps.googleusercontent.com"
SERVER = "https://group.example"


def test_invitation_roundtrip_and_every_position():
    secret = secrets.token_urlsafe()
    for server, name in [(SERVER, "Family"), (None, None), (SERVER, "मित्र")]:
        code = group.encode(CLIENT, secret, server, name)
        assert bool(group.decode(code) == [CLIENT, secret, server, name])
        assert len(group.checksum(code).split("-")) == 4
        for pos, char in enumerate(code):
            with pytest.raises(group.SetupError):
                group.decode(code[:pos] + ("x" if char != "x" else "y") + code[pos+1:])


def test_invalid_invitation_and_garbage():
    rng = random.Random(6)
    for value in [None, [], {}, 42, "QM2.eA.0000000000000000", "x"*2001, "\ud800"]:
        with pytest.raises(group.SetupError):
            group.decode(value)
    for _ in range(500):
        with pytest.raises(group.SetupError):
            group.decode("QM1." + rng.randbytes(rng.randrange(2048)).decode("latin1"))


def test_invalid_fields():
    for value in ("", " ", " \n", None, 5):
        with pytest.raises(group.SetupError):
            group.pair(CLIENT, value)
    for server in ("http://group.example", SERVER + "/path", SERVER + ":99999",
                   "https://127.0.0.1", SERVER + "?q=x", "https://a@group.example"):
        with pytest.raises(group.SetupError):
            group.encode(CLIENT, secrets.token_urlsafe(), server)
    for name in ("a\nb", "a\x00", "x"*41, "a\u202e", 123):
        with pytest.raises(group.SetupError):
            group.encode(CLIENT, secrets.token_urlsafe(), None, name)


def test_web_and_invalid_file_rejected(tmp_path):
    path = tmp_path / "input.json"
    path.write_text('{"web":{}}')
    with pytest.raises(group.SetupError, match="This is a Web client"):
        group.import_file(path)
    for body in ("[]", "{}", "{", '{"installed":{"client_id":"bad"}}'):
        path.write_text(body)
        with pytest.raises(group.SetupError):
            group.import_file(path)


def bridge():
    return SetupBridge(Mock(session_state="SIGNED_OUT", account_email=""))


def test_review_needs_confirmation_and_never_logs_secrets(monkeypatch, caplog):
    api = bridge()
    secret = secrets.token_urlsafe()
    code = group.encode(CLIENT, secret, SERVER, "<team>")
    check = Mock(return_value=SERVER)
    monkeypatch.setattr(group, "health", check)
    monkeypatch.setattr(group, "current", lambda: None)
    saved = Mock()
    monkeypatch.setattr(group, "store", saved)
    reply = api.request("paste", {"code": code})
    assert reply["success"]
    assert bool(secret not in str(reply) and code not in str(reply))
    data = {"handle": reply["handle"], "server": SERVER}
    assert not api.request("save", data)["success"]
    assert not api.request("save", dict(data, skip=True))["success"]
    assert not check.called and not saved.called
    assert api.request("save", dict(data, confirmed=True))["success"]
    assert check.call_count == saved.call_count == 1
    assert not api.request("save", data)["success"]
    assert not api.request("paste", {"code": code+"!"})["success"]
    assert bool(secret not in caplog.text and code not in caplog.text)


def test_private_server_rejected_before_connect(monkeypatch):
    monkeypatch.setattr(group.socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(group.SetupError, match="secure group"):
        group.health(SERVER)


def test_setup_storage_and_skip(monkeypatch):
    secret = secrets.token_urlsafe()
    api = bridge()
    monkeypatch.setattr(group, "health", lambda *_: pytest.fail("unexpected network check"))
    review = api.request("manual", {"clientId": CLIENT, "secret": secret})
    assert api.request("save", {"handle": review["handle"], "skip": True})["success"]
    assert bool(secret.encode() not in group.path().read_bytes())
    assert bool(group.load() == group.pair(CLIENT, secret))
    assert api.request("status", {})["configured"]
    assert api.request("leave", {})["success"]
    assert config.load_google_client_config()[0] is None
    assert not api.request("status", {})["configured"]


def test_scope_comparison():
    gmail._check_permissions("openid email profile https://mail.google.com/")
    with pytest.raises(gmail.GmailAuthError, match="every permission"):
        gmail._check_permissions("openid email")


def test_actual_exchange_and_refresh_request_bodies(monkeypatch, caplog):
    secret = secrets.token_urlsafe()
    group.store(group.pair(CLIENT, secret))
    methods = []
    saved = []
    identity = SimpleNamespace(addresses=[SimpleNamespace(value="tester@example.invalid")],
                               subject="subject", issuer="issuer")

    def intercept(self, request, **kwargs):
        form = parse_qs(request.body.decode() if isinstance(request.body, bytes) else request.body)
        methods.append((form["grant_type"][0], form.get("client_secret") == [secret],
                        form.get("client_id") == [CLIENT], "code_verifier" in form))
        res = requests.Response()
        res.status_code = 200
        res.request = request
        res.url = request.url
        res._content = json.dumps(dict(access_token="mock", token_type="Bearer", expires_in=3600,
                                       refresh_token="mock", id_token="mock")).encode()
        return res

    monkeypatch.setattr(requests.sessions.Session, "send", intercept)
    monkeypatch.setattr(gmail.webbrowser, "open", lambda *a, **kw: True)
    monkeypatch.setattr(gmail, "_wait_for_callback", lambda *a, **kw: "mock")
    monkeypatch.setattr(gmail, "_profile_metadata", lambda *a: ("", ""))
    monkeypatch.setattr(gmail, "_save_credentials", lambda creds, *a, **kw: saved.append(creds))
    monkeypatch.setattr("core.vault.identity.google_identity", lambda *a, **kw: identity)
    gmail.authorize_google_account()
    assert saved[0].client_secret is None
    gmail._refresh_public_client_credentials(saved[0], group.load()[1])
    assert methods == [("authorization_code", True, True, True), ("refresh_token", True, True, False)]
    assert bool(secret not in caplog.text)
