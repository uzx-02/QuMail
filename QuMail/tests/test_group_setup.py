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
    for granted in (
        None,
        "openid email profile https://mail.google.com/",
        "https://mail.google.com/ https://www.googleapis.com/auth/userinfo.profile https://www.googleapis.com/auth/userinfo.email openid",
        "email https://mail.google.com/ profile openid",
        ["https://www.googleapis.com/auth/userinfo.email", "openid", "https://mail.google.com/", "profile"],
        "openid email profile https://mail.google.com/ https://www.googleapis.com/auth/extra",
    ):
        gmail._check_permissions(granted)
    for incomplete in (
        "",
        "openid email",
        "openid email profile",
        "https://mail.google.com/ openid email",
        "https://mail.google.com/ email profile",
    ):
        with pytest.raises(gmail.GmailAuthError, match="every permission") as exc:
            gmail._check_permissions(incomplete)
        assert exc.value.code == "PARTIAL_CONSENT"
        assert exc.value.stage == "scope_check"


def test_oauth_warning_and_stage_diagnostics_never_log_secrets(monkeypatch, caplog):
    secret = secrets.token_urlsafe(24)
    fake_code = "4/" + secrets.token_urlsafe(24)
    group.store(group.pair(CLIENT, secret))

    class FakeScopeWarning(Warning):
        new_scope = ["openid", "email"]

    def warn_fetch(*a, **kw):
        raise FakeScopeWarning(f"Scope changed; client_secret={secret} code={fake_code}")

    monkeypatch.setattr(gmail.InstalledAppFlow, "from_client_config",
                        lambda *a, **kw: SimpleNamespace(
                            redirect_uri="", code_verifier="",
                            authorization_url=lambda **kw: ("https://accounts.google.com/o/oauth2/auth", kw.get("state", "s")),
                            fetch_token=warn_fetch,
                            oauth2session=SimpleNamespace(close=lambda: None),
                        ))
    monkeypatch.setattr(gmail.webbrowser, "open", lambda *a, **kw: True)
    monkeypatch.setattr(gmail, "_wait_for_callback", lambda *a, **kw: fake_code)
    monkeypatch.setattr(gmail.secrets, "compare_digest", lambda a, b: True)
    with caplog.at_level("WARNING"):
        with pytest.raises(gmail.GmailAuthError) as exc:
            gmail.authorize_google_account()
    assert exc.value.code == "PARTIAL_CONSENT"
    assert exc.value.stage == "scope_check"
    assert secret not in caplog.text and fake_code not in caplog.text

    class FakeTokenError(RuntimeError):
        error = "invalid_grant"
        description = f"Bad code {fake_code} secret {secret}"

    monkeypatch.setattr(gmail.InstalledAppFlow, "from_client_config",
                        lambda *a, **kw: SimpleNamespace(
                            redirect_uri="", code_verifier="",
                            authorization_url=lambda **kw: ("https://accounts.google.com/o/oauth2/auth", kw.get("state", "s")),
                            fetch_token=lambda *a, **kw: (_ for _ in ()).throw(FakeTokenError(secret)),
                            oauth2session=SimpleNamespace(close=lambda: None),
                        ))
    caplog.clear()
    with caplog.at_level("WARNING"):
        with pytest.raises(gmail.GmailAuthError) as exc:
            gmail.authorize_google_account()
    assert exc.value.stage == "code_exchange"
    assert "stage=code_exchange" in caplog.text
    assert "error=invalid_grant" in caplog.text
    assert secret not in caplog.text and fake_code not in caplog.text

    safe_err = type("SafeErr", (RuntimeError,), {"error": "invalid_client", "description": "client_secret is missing."})()
    detail = gmail._safe_google_error_detail(safe_err, (secret,))
    assert 'error=invalid_client' in detail
    assert 'error_description="client_secret is missing."' in detail


def test_oauth_warning_accepted_scope_proceeds(monkeypatch):
    secret = secrets.token_urlsafe(24)
    group.store(group.pair(CLIENT, secret))
    identity = SimpleNamespace(
        addresses=[SimpleNamespace(value="tester@example.invalid")],
        subject="subject",
        issuer="https://accounts.google.com",
    )
    accepted_scope = "openid email profile https://mail.google.com/"

    class AcceptedScopeWarning(Warning):
        new_scope = accepted_scope.split()

    token = {
        "access_token": "mock-access",
        "refresh_token": "mock-refresh",
        "id_token": "mock-id",
        "scope": accepted_scope,
    }
    creds = SimpleNamespace(
        token="mock-access",
        refresh_token="mock-refresh",
        id_token="mock-id",
        granted_scopes=accepted_scope.split(),
        scopes=accepted_scope.split(),
        expiry=None,
    )
    fake_session = SimpleNamespace(token=token, close=lambda: None)

    def warn_then_succeed(*a, **kw):
        raise AcceptedScopeWarning("Scope has changed from requested to granted")

    monkeypatch.setattr(gmail.InstalledAppFlow, "from_client_config",
                        lambda *a, **kw: SimpleNamespace(
                            redirect_uri="", code_verifier="",
                            authorization_url=lambda **kw: ("https://accounts.google.com/o/oauth2/auth", kw.get("state", "s")),
                            fetch_token=warn_then_succeed,
                            credentials=creds,
                            oauth2session=fake_session,
                        ))
    monkeypatch.setattr(gmail.webbrowser, "open", lambda *a, **kw: True)
    monkeypatch.setattr(gmail, "_wait_for_callback", lambda *a, **kw: "mock-code")
    monkeypatch.setattr(gmail, "_profile_metadata", lambda *a: ("", ""))
    monkeypatch.setattr(gmail, "_save_credentials", lambda *a, **kw: None)
    monkeypatch.setattr("core.vault.identity.google_identity", lambda *a, **kw: identity)
    monkeypatch.setattr(gmail.secrets, "compare_digest", lambda a, b: True)

    result = gmail.authorize_google_account()
    assert result["success"] is True
    assert result["email"] == "tester@example.invalid"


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
