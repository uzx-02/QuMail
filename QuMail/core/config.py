# core/config.py — App-wide constants. Single source of truth.
# Do not import from any other QuMail module here.
# Do not store runtime state here — use core/session.py for that.
import os
import base64
from typing import Any

# --- TQR Levels ---
TQR_LEVEL_OTP    = 1   # One-Time Pad — QKD key required
TQR_LEVEL_AES    = 2   # AES-256-GCM seeded with QKD key — QKD key required
TQR_LEVEL_MLKEM  = 3   # ML-KEM FIPS 203 — no QKD key required
TQR_DEFAULT      = TQR_LEVEL_AES  # Default level for new sessions

# --- KME / Virtual Node ---
KME_HOST         = "127.0.0.1"
KME_PORT         = 5000
KME_BASE_URL     = f"http://{KME_HOST}:{KME_PORT}"
KME_API_PATH     = "/api/v1/keys"
KME_KEY_SIZE     = 256   # bits — 256-bit quantum key per request
KME_TIMEOUT_SEC  = 5     # seconds before KME request is considered failed

# --- Portal (Insecure Recipient) ---
PORTAL_HOST      = "127.0.0.1"
PORTAL_PORT      = 5001
PORTAL_LINK_TTL  = 3600  # seconds — portal link expires after 1 hour

# --- MIME ---
MIME_PROTOCOL    = "application/qumail-pgp"
MIME_CONTROL_TYPE = "application/qumail-control"
MIME_PAYLOAD_TYPE = "application/octet-stream"

# --- Certificate Output ---
CERT_OUTPUT_DIR  = "certs"        # relative to project root — created at runtime if missing
SEND_KEYS_DIR    = "secrets/send_keys"  # encrypted ML-KEM private keys, keyed by cert ID

# --- OAuth2: Dynamic Secret Paths ---
import sys
import json
import shutil
import tempfile
import re
from pathlib import Path

def _is_writable_dir(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        # UI and background threads can check the same profile concurrently.
        with tempfile.NamedTemporaryFile(dir=d, prefix=".write_probe_") as probe:
            probe.write(b"ok")
        return True
    except Exception:
        return False

def get_user_data_dir() -> Path:
    """Return canonical application data directory across Windows and POSIX."""
    # Test builds fail closed if their own profile is unavailable.
    if getattr(sys, "frozen", False):
        directory = Path(os.environ["LOCALAPPDATA"]) / "QuMail-Test"
    else:
        directory = Path(os.environ.get("QUMAIL_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "QuMail-Test")
    if not _is_writable_dir(directory):
        raise RuntimeError("QuMail Test profile unavailable")
    return directory.resolve()


def get_user_config_dir() -> Path:
    """Return canonical user configuration directory: %LOCALAPPDATA%\\QuMail\\config."""
    cfg = get_user_data_dir() / "config"
    if not _is_writable_dir(cfg):
        cfg = get_user_data_dir()
    return cfg.resolve()

def get_google_client_secrets_path() -> Path:
    """Canonical path to user's Google OAuth client secrets file."""
    return get_user_config_dir() / "google_client_secret.json"


def _bundled_resource_path(filename: str) -> Path | None:
    """Return a read-only release resource when running from a bundle.

    Release resources are deliberately distinct from per-user configuration:
    users may override the OAuth configuration for recovery or development, but
    a normal installed build must never require them to import a JSON file.
    """
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates.extend((
            bundle_root / "resources" / filename,
            Path(sys.executable).parent / "resources" / filename,
            Path(sys.executable).parent / "_internal" / "resources" / filename,
        ))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None

def get_gmail_token_path(email: str = "") -> Path:
    """Canonical path to user's encrypted Gmail OAuth token file (supports per-account tokens)."""
    cfg = get_user_config_dir()
    if email and "@" in email:
        safe_name = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', email.strip().lower())
        return cfg / f"gmail_token_{safe_name}.json"
    return cfg / "gmail_token.json"

def get_oauth_master_key_path() -> Path:
    """Canonical path to Fernet master key for token encryption."""
    return get_user_config_dir() / "oauth_master.key"

def get_custom_account_path() -> Path:
    """Canonical path to custom mailbox configuration."""
    return get_user_config_dir() / "custom_account.json"

def get_vault_path() -> Path:
    """Canonical path to default user SQLite encrypted vault."""
    return get_user_data_dir() / "vault.sqlite"

def validate_google_client_config(content: Any, *, require_secret: bool = False) -> tuple[bool, str, dict | None]:
    """Legacy ID-only records remain readable. New setup requires a Desktop pair."""
    invalid = "Choose a valid Google Desktop setup file or check both sign-in details."
    if not isinstance(content, dict):
        return False, invalid, None
    if "web" in content:
        return False, "This is a Web client. Create a client of type Desktop app and download that file.", None
    cfg = content.get("installed")
    if not isinstance(cfg, dict) or "type" in content:
        return False, invalid, None
    client = cfg.get("client_id")
    secret = cfg.get("client_secret")
    if not isinstance(client, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,200}\.apps\.googleusercontent\.com", client):
        return False, invalid, None
    if require_secret or "client_secret" in cfg:
        if not isinstance(secret, str) or not re.fullmatch(r"[!-~]{1,1024}", secret):
            return False, invalid, None
    for key, allowed in {
        "token_uri": ("https://oauth2.googleapis.com/token",),
        "auth_uri": ("https://accounts.google.com/o/oauth2/auth", "https://accounts.google.com/o/oauth2/v2/auth"),
    }.items():
        if key in cfg and cfg[key] not in allowed:
            return False, invalid, None
    return True, "Valid Google Client Configuration", cfg


def load_google_client_config(*, allow_bundled: bool = True) -> tuple[dict | None, str, str | None]:
    """Protected setup takes precedence, including an explicit signed-out record."""
    from core import group_setup
    if group_setup.path().exists():
        try:
            fields = group_setup.load()
            if fields:
                return {"client_id": fields[0], "client_secret": fields[1]}, "group", None
            return None, "removed", group_setup.MISSING
        except Exception:
            return None, "unavailable", "Unlock Windows or replace your group setup."
    candidates = [
        Path(GMAIL_CLIENT_SECRETS_PATH),
        get_user_config_dir() / "gmail_client_secret.json",
        get_user_config_dir() / "google_client_secret.json",
    ]
    for p in candidates:
        if p.is_file():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                valid, msg, cfg = validate_google_client_config(data)
                if valid and cfg:
                    return cfg, str(p), None
                return None, "invalid", msg
            except Exception as exc:
                return None, str(p), str(exc)
    bundled = _bundled_resource_path("google_oauth_client.json")
    if allow_bundled and bundled:
        try:
            with bundled.open("r", encoding="utf-8") as f:
                data = json.load(f)
            valid, msg, cfg = validate_google_client_config(data)
            if valid and cfg:
                return cfg, "bundled-release-resource", None
            return None, "bundled-release-resource", msg
        except Exception as exc:
            return None, "bundled-release-resource", str(exc)
    return None, "missing", "No Google client secrets file found."







def _resolve_secret_path(filename: str) -> str:
    return str((get_user_config_dir() / filename).resolve())


GMAIL_CLIENT_SECRETS_PATH = _resolve_secret_path("gmail_client_secret.json")
GMAIL_TOKEN_PATH          = _resolve_secret_path("gmail_token.json")
CUSTOM_ACCOUNT_PATH       = _resolve_secret_path("custom_account.json")
OAUTH_MASTER_KEY_PATH     = _resolve_secret_path("oauth_master.key")
GMAIL_SCOPES              = [
    "https://mail.google.com/",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]

# --- OAuth2: Yahoo ---
YAHOO_CLIENT_ID     = os.getenv("QUMAIL_YAHOO_CLIENT_ID", "")
YAHOO_CLIENT_SECRET = os.getenv("QUMAIL_YAHOO_CLIENT_SECRET", "")
YAHOO_REDIRECT_URI  = "http://localhost:8765/callback"
YAHOO_TOKEN_PATH    = "secrets/yahoo_token.json"
YAHOO_AUTH_URL      = "https://api.login.yahoo.com/oauth2/request_auth"
YAHOO_TOKEN_URL     = "https://api.login.yahoo.com/oauth2/get_token"
YAHOO_SCOPES        = [
    "mail-r",
    "mail-w",
]

# --- App Metadata ---
APP_NAME         = "QuMail Test"
APP_VERSION      = "1.0.0"

# --- Cloud Public Key Directory & WebLink Gateway ---
def get_directory_server_url() -> str:
    import json
    from urllib.parse import urlsplit
    from core import group_setup
    if group_setup.path().exists():
        try:
            fields = group_setup.load()
            return (fields[2] or "") if fields else ""
        except Exception:
            return ""
    try:
        settings = json.loads((get_vault_path().parent / "settings.json").read_text(encoding="utf-8"))
        url = settings.get("directoryUrl", "").strip().rstrip("/")
        parsed = urlsplit(url)
        if (parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                and not parsed.path and not parsed.query and not parsed.fragment):
            return url
    except (OSError, AttributeError, ValueError):
        pass
    return ""
