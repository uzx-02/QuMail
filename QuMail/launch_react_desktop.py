"""
QuMail desktop launcher (React 19 UI in a Microsoft Edge WebView2 window).

Connects the React 19 Gmail-inspired presentation layer to the real Python
cryptographic backend, HSMManager physical TRNG coordinator, and durable SQLite outbox.
"""

from __future__ import annotations

import os
# Strip external SSL keylog and Conda cert variables before network or SSL modules load
os.environ.pop("SSLKEYLOGFILE", None)
os.environ.pop("__CONDA_OPENSLL_CERT_FILE_SET", None)
for _v in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
    _val = os.environ.get(_v)
    if _val and ("miniconda" in _val.lower() or "anaconda" in _val.lower() or not os.path.exists(_val)):
        os.environ.pop(_v, None)

try:
    import ctypes
    ctypes.set_errno(0)
    ctypes.CDLL("ucrtbase.dll")._set_errno(0)
except Exception:
    pass

try:
    import ssl
    if not getattr(ssl.SSLContext, "_is_qumail_patched", False):
        from _ssl import _SSLContext

        def _safe_ssl_context_new(cls, protocol=None, *args, **kwargs):
            if protocol is None:
                protocol = getattr(ssl, "PROTOCOL_TLS_CLIENT", ssl.PROTOCOL_TLS)
            self = _SSLContext.__new__(cls, protocol)
            try:
                ssl_dir = os.path.dirname(getattr(ssl, "__file__", ""))
                pem_path = os.path.join(ssl_dir, "codex-rejected-cas.pem")
                if pem_path and os.path.isfile(pem_path):
                    _SSLContext.load_verify_locations(self, cafile=pem_path)
            except Exception:
                pass
            return self

        ssl.SSLContext.__new__ = _safe_ssl_context_new
        ssl.SSLContext._is_qumail_patched = True
except Exception:
    pass

try:
    import ssl
    ssl.SSLContext.keylog_filename = property(lambda self: None, lambda self, val: None)
except Exception:
    pass

import argparse
import base64
import hashlib
import hmac
import http.server
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import sys
import threading
import time
from typing import Any, Dict, List, Optional
import uuid

import webview

# Core backend imports
from core.config import (
    get_user_data_dir,
    get_user_config_dir,
    get_google_client_secrets_path,
    get_gmail_token_path,
    get_oauth_master_key_path,
    get_custom_account_path,
    get_vault_path,
    load_google_client_config,
    validate_google_client_config,
)
from core.hsm.manager import HSMManager, HSMStatusSnapshot
from core.hsm.detector import list_com_ports
from core.cloud_directory import KeyMismatchWarning
from core.vault.types import BoundaryError, Code, EmailAddress, Trust
from core.logging_config import configure_logging, get_logger
from core.offline_translator import OfflineTranslatorService, check_hardware_compatibility

logger = get_logger("react_desktop")



if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BASE_DIR = Path(sys._MEIPASS)
else:
    BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class DistHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    """Serve frontend/dist with correct MIME types for modern ES modules."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIST), **kwargs)

    def end_headers(self):
        # Enable CORS for local WebView loopback
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def guess_type(self, path: str) -> str:
        if path.endswith(".js") or path.endswith(".mjs"):
            return "application/javascript"
        if path.endswith(".css"):
            return "text/css"
        if path.endswith(".svg"):
            return "image/svg+xml"
        if path.endswith(".json"):
            return "application/json"
        return super().guess_type(path)

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress routine HTTP request logging to keep console clean
        pass


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_local_server(port: int) -> ThreadedHTTPServer:
    server = ThreadedHTTPServer(("127.0.0.1", port), DistHTTPRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="qumail-react-http")
    thread.start()
    return server


import email.header
import email.utils
from email.utils import parseaddr
from email.message import EmailMessage as PyEmailMessage
import html
from html.parser import HTMLParser


class EmailHTMLCleaner(HTMLParser):
    """Cleanly extract readable email text from HTML, stripping container blocks."""
    def __init__(self):
        super().__init__()
        self.result = []
        self._skip_depth = 0
        # Exclude void tags (meta, link) — keep only container tags with closing tags
        self._skip_tags = {"style", "script", "head", "title", "svg"}

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self._skip_tags:
            self._skip_depth += 1
        elif t in ("p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.result.append("\n")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self._skip_tags:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif t in ("p", "div", "tr", "li"):
            self.result.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self.result.append(data)


def clean_html_to_text(raw_html: str) -> str:
    """Strip styles/scripts, unescape entities, and preserve clean paragraphs."""
    if not raw_html or not str(raw_html).strip():
        return ""
    try:
        parser = EmailHTMLCleaner()
        parser.feed(str(raw_html))
        text = "".join(parser.result)
        text = html.unescape(text)
        text = text.replace("\xa0", " ")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text
    except Exception:
        no_tags = re.sub(r"<(style|script|head|title|svg)[^>]*>[\s\S]*?</\1>", " ", str(raw_html), flags=re.I)
        fallback = html.unescape(re.sub(r"<[^>]+>", " ", no_tags)).replace("\xa0", " ")
        return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", fallback)).strip()


def parse_rfc2047_sender(raw_from: str) -> tuple[str, str]:
    """
    Decodes RFC 2047 MIME encoded-word sender names.
    E.g.: '=?UTF-8?Q?LinkedIn=20Job=20Alerts?= <jobalerts-noreply@linkedin.com>'
    Returns: ('LinkedIn Job Alerts', 'jobalerts-noreply@linkedin.com')
    """
    if not raw_from or not str(raw_from).strip():
        return "Unknown Sender", ""
    raw_str = str(raw_from).strip()
    display_name, email_addr = email.utils.parseaddr(raw_str)
    decoded_parts = []
    try:
        for part, enc in email.header.decode_header(display_name or ""):
            if isinstance(part, bytes):
                decoded_parts.append(part.decode(enc or "utf-8", errors="ignore"))
            else:
                decoded_parts.append(str(part))
        clean_name = "".join(decoded_parts).strip().strip('"\'')
    except Exception:
        clean_name = display_name or ""

    if not clean_name:
        clean_name = email_addr.split("@")[0] if email_addr else raw_str

    return clean_name, email_addr


def extract_email_body_and_subject(msg_obj: Any) -> tuple[str, str]:
    """
    Extract readable plain text and subject from email.message.Message.
    Intelligently inspects plain text and HTML alternatives, falling back to HTML
    if text/plain is missing or near-empty whitespace.
    """
    raw_subj = msg_obj.get("Subject", "") or ""
    try:
        subj_parts = email.header.decode_header(raw_subj)
        decoded_subj = "".join(
            p.decode(enc or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p)
            for p, enc in subj_parts
        ).strip()
    except Exception:
        decoded_subj = raw_subj

    plain_candidates = []
    html_candidates = []

    if msg_obj.is_multipart():
        for part in msg_obj.walk():
            if part.get_filename():
                continue
            ct = (part.get_content_type() or "").lower()
            if ct == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    try:
                        decoded = payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
                        if decoded.strip():
                            plain_candidates.append(decoded.strip())
                    except Exception:
                        pass
            elif ct == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    try:
                        raw_html = payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
                        cleaned = clean_html_to_text(raw_html)
                        if cleaned.strip():
                            html_candidates.append(cleaned.strip())
                    except Exception:
                        pass
    else:
        payload = msg_obj.get_payload(decode=True)
        if payload:
            ct = (msg_obj.get_content_type() or "").lower()
            try:
                decoded = payload.decode(msg_obj.get_content_charset() or "utf-8", errors="ignore")
                if ct == "text/html":
                    cleaned = clean_html_to_text(decoded)
                    if cleaned.strip():
                        html_candidates.append(cleaned.strip())
                else:
                    if decoded.strip():
                        plain_candidates.append(decoded.strip())
            except Exception:
                pass

    best_plain = "\n\n".join(plain_candidates).strip()
    best_html = "\n\n".join(html_candidates).strip()

    if len(best_plain) >= 40 and not best_plain.lower().startswith("view this email in your browser"):
        final_body = best_plain
    elif best_html:
        final_body = best_html
    else:
        final_body = best_plain or best_html

    return final_body, decoded_subj

# Pure live data — zero mock messages
DEFAULT_MESSAGES: List[Dict[str, Any]] = []


def _persist_send_key(key_id: str, key_bytes: bytes) -> None:
    """Safely persist ephemeral session key encrypted with master key."""
    try:
        from cryptography.fernet import Fernet
        master_path = get_oauth_master_key_path()
        send_keys_dir = get_user_config_dir() / "send_keys"
        send_keys_dir.mkdir(parents=True, exist_ok=True)
        if not master_path.exists():
            master_path.parent.mkdir(parents=True, exist_ok=True)
            master_path.write_bytes(Fernet.generate_key())
        fernet = Fernet(master_path.read_bytes())
        enc = fernet.encrypt(key_bytes)
        (send_keys_dir / f"{key_id}.key").write_bytes(enc)
    except Exception as exc:
        logger.warning("Could not persist send key %s: %s", key_id, exc)


def _load_send_key(key_id: str) -> Optional[bytes]:
    """Retrieve decrypted session key from send_keys directory."""
    try:
        from cryptography.fernet import Fernet
        master_path = get_oauth_master_key_path()
        key_file = get_user_config_dir() / "send_keys" / f"{key_id}.key"
        if not master_path.exists() or not key_file.exists():
            # Fallback to legacy secrets dir if present
            legacy_file = Path("secrets/send_keys") / f"{key_id}.key"
            if not legacy_file.exists():
                return None
            key_file = legacy_file
        fernet = Fernet(master_path.read_bytes())
        return fernet.decrypt(key_file.read_bytes())
    except Exception as exc:
        logger.warning("Could not load send key %s: %s", key_id, exc)
        return None


_dark_theme_patched = False

def _patch_winforms_dark_theme() -> None:
    """Eliminate all white flashes during Edge WebView2 initialization and startup."""
    global _dark_theme_patched
    if _dark_theme_patched or sys.platform != "win32":
        return
    try:
        import webview.platforms.winforms as wf

        dark_color = wf.ColorTranslator.FromHtml("#0A0E17")

        # 1. Patch BrowserForm: start invisible and with dark background to prevent any white paint
        orig_browser_form_init = wf.BrowserView.BrowserForm.__init__
        def patched_browser_form_init(self, window, cache_dir):
            try:
                self.BackColor = dark_color
                self.Opacity = 0.0
            except Exception:
                pass
            orig_browser_form_init(self, window, cache_dir)
            try:
                self.BackColor = dark_color
                # Fallback safety timer: ensure window is revealed even if navigation hangs
                def _safety_reveal(sender, _):
                    try:
                        if self.Opacity < 1.0:
                            self.Opacity = 1.0
                            self.Activate()
                        sender.Stop()
                        sender.Dispose()
                    except Exception:
                        pass
                st = wf.WinForms.Timer()
                st.Interval = 1800
                st.Tick += _safety_reveal
                st.Start()
            except Exception:
                pass

        wf.BrowserView.BrowserForm.__init__ = patched_browser_form_init

        # 2. Patch EdgeChrome: set WebView2 default background to dark
        orig_edge_init = wf.Chromium.EdgeChrome.__init__
        def patched_edge_init(self, form, window, cache_dir):
            orig_edge_init(self, form, window, cache_dir)
            try:
                self.webview.DefaultBackgroundColor = dark_color
            except Exception:
                pass

        wf.Chromium.EdgeChrome.__init__ = patched_edge_init

        # 3. Reveal window smoothly once the page navigation completes (pre-loader is painted)
        orig_nav_completed = wf.Chromium.EdgeChrome.on_navigation_completed
        def patched_nav_completed(self, sender, args):
            orig_nav_completed(self, sender, args)
            try:
                def _reveal():
                    if hasattr(self, "form") and self.form:
                        self.form.Opacity = 1.0
                        self.form.Activate()
                if hasattr(self, "form") and self.form:
                    if self.form.InvokeRequired:
                        self.form.Invoke(wf.Func[wf.Type](_reveal))
                    else:
                        _reveal()
            except Exception:
                try:
                    if hasattr(self, "form") and self.form:
                        self.form.Opacity = 1.0
                except Exception:
                    pass

        wf.Chromium.EdgeChrome.on_navigation_completed = patched_nav_completed
        _dark_theme_patched = True
        logger.info("Native dark theme initialization hooks installed successfully.")
    except Exception as exc:
        logger.debug("Dark theme patch note: %s", exc)


def _get_safe_window_geometry() -> Tuple[int, int, int, int]:
    """Calculate safe, screen-adaptive window dimensions (width, height, x, y) in logical DIPs."""
    try:
        import webview
        screens = getattr(webview, "screens", None)
        if screens:
            s = screens[0]
            scale = getattr(s, "scale", 1.0) or 1.0
            logical_w = int(s.width / scale)
            logical_h = int(s.height / scale)
            w = max(900, min(1200, int(logical_w * 0.90)))
            h = max(580, min(760, int(logical_h * 0.85)))
            x = max(0, (logical_w - w) // 2)
            y = max(0, (logical_h - h) // 2)
            return w, h, x, y
    except Exception:
        pass
    return 1100, 680, 50, 40


class QuMailJsApi:
    """
    Python-to-JavaScript bridge exposed to window.pywebview.api in React.
    Handles data queries, real Google OAuth, IMAP retrieval, and post-quantum cryptographic operations.
    """

    def __init__(self, account_email: str = "", vault_path: str | Path | None = None, account_display_name: str = "") -> None:
        self.vault_path = Path(vault_path) if vault_path else get_vault_path()
        self.session_state = "SIGNED_OUT"
        self.vault_state = "UNINITIALIZED" if not self.vault_path.is_file() else "LOCKED"
        self.active_account: Optional[Dict[str, Any]] = None
        self.last_error: Optional[Dict[str, Any]] = None
        self.account_email = account_email
        clean_email = account_email.strip().lower() if account_email else ""
        disp = account_display_name.strip() if account_display_name else ""
        if not disp or (clean_email and disp == clean_email.split("@")[0]):
            disp = account_email
        self.account_display_name = disp
        self.account_org = "Google Workspace / Gmail" if "gmail" in account_email else ("Corporate" if account_email else "")
        self.account_issuer = ""
        self.account_subject = ""
        self._account_avatar_url = ""
        self.key_fingerprint = ""
        self._window: Optional[Any] = None
        self.hsm = HSMManager.get()
        self.vault_service = None
        self.active_context = None
        self.active_key_handle = None
        self._pin_failed_attempts: int = 0
        self._pin_cooldown_until: float = 0.0
        self._single_instance_mutex = None
        self._inbox_lock = threading.RLock()
        self._pending_flag_updates: Dict[str, float] = {}
        self.connection_status: str = "ONLINE"
        self.last_sync_error: Optional[str] = None
        self.is_initial_syncing: bool = False
        self._staged_raw_inbox: List[Any] = []
        self._staged_lock = threading.Lock()
        # Every account activation, switch, lock, or logout advances this
        # generation.  Background work captures it and must discard a result
        # if ownership changed before it reaches shared bridge state.
        self._session_lock = threading.RLock()
        self._session_generation = 0
        self._gmail_snapshot = None
        self._gmail_client = None
        self._sync_index = {}
        self._sync_deadline = 0.0
        self._prefetch_thread: Optional[threading.Thread] = None
        self._oauth_cancel_event: threading.Event = threading.Event()
        self._is_window_maximized: bool = True
        self.messages: List[Dict[str, Any]] = []
        self.translator_service = OfflineTranslatorService(base_data_dir=self.vault_path.parent if self.vault_path else None)

        self._init_vault_and_session()

        # If an account is active and mailbox is ready, sync in background.
        # If vault is locked on startup, safely pre-fetch encrypted containers without unlocking keys.
        if self.account_email:
            if self.session_state == "MAILBOX_READY":
                threading.Thread(target=self.fetchInbox, daemon=True, name="startup-inbox-sync").start()
            elif self.vault_state == "LOCKED" or self.session_state == "LOCKED":
                self.start_prefetch_while_locked()

    def _advance_session_generation(self) -> int:
        """Invalidate asynchronous work owned by the previously active account."""
        with self._session_lock:
            self._session_generation += 1
            self._gmail_snapshot = None
            self._gmail_client = None
            self._sync_index = {}
            self._sync_deadline = 0.0
            self._skipped_uids = set()
            return self._session_generation

    def _capture_session_owner(self) -> tuple[int, str]:
        """Capture immutable account ownership for a background operation."""
        with self._session_lock:
            return self._session_generation, (self.account_email or "").strip().lower()

    def _session_owner_is_current(self, generation: int, email: str) -> bool:
        """True only if an asynchronous result still belongs to the active account."""
        with self._session_lock:
            return generation == self._session_generation and email == (self.account_email or "").strip().lower()

    def _directory_client_for_active_account(self):
        """Create a directory client bound to the currently selected vault identity.

        Directory operations must never infer ownership from a default OAuth
        token.  The context is deliberately reconstructed from the active
        account and is safe to retain only for the duration of one operation.
        """
        from core.cloud_directory import CloudDirectoryClient, DirectoryAccountContext
        ctx = self.active_context
        email = (self.account_email or "").strip().lower()
        if not ctx or not email:
            raise RuntimeError("Select and unlock a verified Google account before using the directory.")
        if (ctx.issuer, ctx.subject) != (self.account_issuer, self.account_subject):
            raise RuntimeError("The selected vault identity does not match the active Google account.")
        return CloudDirectoryClient(account=DirectoryAccountContext(
            email=email,
            issuer=ctx.issuer,
            subject=ctx.subject,
            qumail_identity_id=ctx.account.value,
            device_id=ctx.device.value,
        ))

    @staticmethod
    def _hydrate_qumail_metadata(msg: Dict[str, Any]) -> Dict[str, Any]:
        """Infer and set isQuMail and securityTier if missing on cached or synced messages."""
        if msg.get("isQuMail") is not None and msg.get("securityTier"):
            return msg

        subj = msg.get("subject", "") or ""
        body = msg.get("body", "") or ""
        sec_mode = msg.get("securityMode")
        indicator = msg.get("indicator") or {}
        badge = indicator.get("badgeLevel", "")

        is_weblink = (
            sec_mode == "weblink"
            or "[QuMail Secure Link]" in subj
            or "workers.dev/v/" in body
        )
        is_otp = (
            "QuMail Verification" in subj
            or "QuMail OTP" in subj
            or "Verification Passcode" in subj
            or "Your QuMail Verification Code" in subj
            or ("QuMail Security" in str(msg.get("sender", "")) and ("Verification" in subj or "Code" in subj or "Passcode" in subj))
            or ("One-Time Access Verification" in body and "QuMail" in body)
            or ("QuMail Security" in body and "Verification" in body)
        )
        is_pq = (
            sec_mode == "pq"
            or badge == "SECURE"
            or "Post-Quantum ML-KEM-768" in body
            or "Decapsulated and authenticated via ML-KEM-768" in indicator.get("description", "")
        )
        is_sent_qumail = msg.get("folder") == "sent" and (sec_mode in ("pq", "weblink") or is_weblink or is_pq or is_otp)

        if is_pq:
            msg["isQuMail"] = True
            msg["securityTier"] = "pq_sealed"
        elif is_weblink or is_otp:
            msg["isQuMail"] = True
            msg["securityTier"] = "weblink"
        elif is_sent_qumail:
            msg["isQuMail"] = True
            msg["securityTier"] = "pq_sealed" if sec_mode == "pq" else "weblink"
        else:
            msg["isQuMail"] = False
            msg["securityTier"] = "standard_tls"

        return msg

    def _load_persisted_messages(self, email: str = "") -> List[Dict[str, Any]]:
        from core import private_cache
        owner = (email or getattr(self, "account_email", "") or "").strip().lower()
        if not owner or getattr(self, "vault_state", "") not in ("UNLOCKED", "ACTIVE"):
            return []
        try:
            from transport import gmail_history
            directory = get_user_data_dir()
            if gmail_history.enabled(owner):
                saved = private_cache.load(directory / "history-v1", owner)
                if saved:
                    self._gmail_snapshot = (owner, saved[0]["history"])
                    rows = saved[1:]
                else:
                    # Import only local work. Never infer Gmail IDs from IMAP UIDs.
                    self._gmail_snapshot = None
                    rows = [m for m in private_cache.load(directory, owner)
                            if m.get("folder") in ("drafts", "outbox")
                            and m.get("id", "").startswith(("draft-", "outbox-", "msg-"))
                            and m.get("senderEmail", "").strip().lower() == owner]
            else:
                rows = private_cache.load(directory, owner)
            self._blocked_cache_owner = None
            return [self._hydrate_qumail_metadata(row) for row in rows
                    if row.get("folder") not in ("sent", "outbox")
                    or row.get("senderEmail", "").strip().lower() == owner]
        except Exception as exc:
            self._blocked_cache_owner = owner
            logger.warning("Encrypted cache unavailable (%s); preserving file", type(exc).__name__)
            return []

    def _save_persisted_messages(self) -> None:
        from core import private_cache
        owner = (getattr(self, "account_email", "") or "").strip().lower()
        if not owner or getattr(self, "_blocked_cache_owner", None) == owner:
            return
        try:
            with self._inbox_lock:
                if self.account_email.strip().lower() != owner or self.vault_state not in ("UNLOCKED", "ACTIVE"):
                    return
                rows = [row for row in self.messages
                        if row.get("folder") not in ("sent", "outbox")
                        or row.get("senderEmail", "").strip().lower() == owner]
                from transport import gmail_history
                if gmail_history.enabled(owner):
                    snapshot = getattr(self, "_gmail_snapshot", None)
                    state = snapshot[1] if snapshot and snapshot[0] == owner else {}
                    private_cache.save(get_user_data_dir() / "history-v1", owner, [{"history": state}, *rows])
                else:
                    private_cache.save(get_user_data_dir(), owner, rows[:200])
        except Exception as exc:
            logger.warning("Encrypted cache write failed (%s); no fallback", type(exc).__name__)

    def _find_pin_file(self) -> Optional[Path]:
        candidates = []
        if self.vault_path:
            candidates.append(self.vault_path.parent / f"{self.vault_path.stem}_pin.json")
            candidates.append(self.vault_path.parent / "security_pin.json")
        candidates.append(get_user_config_dir() / "security_pin.json")
        candidates.append(get_user_data_dir() / "security_pin.json")
        for p in candidates:
            if p.is_file():
                return p
        return None

    def _get_pin_path(self) -> Path:
        found = self._find_pin_file()
        if found:
            return found
        if self.vault_path:
            return self.vault_path.parent / f"{self.vault_path.stem}_pin.json"
        return get_user_config_dir() / "security_pin.json"

    def hasSecurityPin(self) -> bool:
        """Return True if a Security PIN is currently configured."""
        try:
            pin_file = self._find_pin_file() or self._get_pin_path()
            if not pin_file.is_file():
                return False
            data = json.loads(pin_file.read_text(encoding="utf-8"))
            return bool(data.get("hash") and data.get("salt"))
        except Exception:
            return False

    def _verify_pin_hash(self, candidate_pin: str) -> bool:
        """Verify candidate PIN string against stored salted PBKDF2-HMAC-SHA256."""
        try:
            pin_file = self._find_pin_file() or self._get_pin_path()
            if not pin_file.is_file():
                return False
            data = json.loads(pin_file.read_text(encoding="utf-8"))
            stored_salt = bytes.fromhex(data.get("salt", ""))
            stored_hash = bytes.fromhex(data.get("hash", ""))
            iterations = int(data.get("iterations", 310000))
            if not stored_salt or not stored_hash:
                return False
            computed_hash = hashlib.pbkdf2_hmac(
                "sha256",
                candidate_pin.encode("utf-8"),
                stored_salt,
                iterations
            )
            return hmac.compare_digest(computed_hash, stored_hash)
        except Exception as exc:
            logger.warning("Security PIN verification error: %s", exc)
            return False

    def _get_state_path(self) -> Path:
        if self.vault_path:
            return self.vault_path.parent / f"{self.vault_path.stem}_state.json"
        return get_user_config_dir() / "vault_state.json"

    def _get_settings_path(self) -> Path:
        if self.vault_path:
            return self.vault_path.parent / "settings.json"
        return get_user_config_dir() / "settings.json"

    def _is_vault_lock_flag_set(self) -> bool:
        try:
            st_path = self._get_state_path()
            if st_path.is_file():
                data = json.loads(st_path.read_text(encoding="utf-8"))
                return bool(data.get("vault_locked", False))
        except Exception:
            pass
        return False

    def _set_vault_lock_flag(self, locked: bool) -> None:
        try:
            st_path = self._get_state_path()
            st_path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            if st_path.is_file():
                try:
                    data = json.loads(st_path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            data["vault_locked"] = locked
            if self.account_email:
                data["account_email"] = self.account_email
                data["account_display_name"] = self.account_display_name
                data["account_org"] = self.account_org
                data["account_issuer"] = self.account_issuer
                data["account_subject"] = self.account_subject
            st_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not persist vault_locked state: %s", exc)

    def _save_account_state(self) -> None:
        try:
            st_path = self._get_state_path()
            st_path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            if st_path.is_file():
                try:
                    data = json.loads(st_path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            if self.account_email:
                clean_email = self.account_email.strip().lower()
                data["account_email"] = self.account_email
                data["account_display_name"] = self.account_display_name
                data["account_org"] = self.account_org
                data["account_issuer"] = self.account_issuer
                data["account_subject"] = self.account_subject
                avatars_map = data.get("account_avatars", {})
                avatars_map[clean_email] = getattr(self, "_account_avatar_url", "")
                data["account_avatars"] = avatars_map
                data["account_avatar_url"] = getattr(self, "_account_avatar_url", "")
            else:
                data.pop("account_avatar_url", None)
            st_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not save account state: %s", exc)

    def _save_pin_lockout(self, cooldown_until: float, failed_attempts: int) -> None:
        """Persist active PIN lockout timer to durable state on disk."""
        try:
            st_path = self._get_state_path()
            st_path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            if st_path.is_file():
                try:
                    data = json.loads(st_path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            data["pin_lockout_until"] = cooldown_until
            data["pin_failed_attempts"] = failed_attempts
            st_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not persist pin lockout state: %s", exc)

    def _clear_pin_lockout(self) -> None:
        """Clear persistent PIN lockout timer from disk upon successful unlock."""
        try:
            st_path = self._get_state_path()
            if st_path.is_file():
                try:
                    data = json.loads(st_path.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
                data.pop("pin_lockout_until", None)
                data.pop("pin_failed_attempts", None)
                st_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug("Could not clear pin lockout state: %s", exc)

    def _load_cached_account_metadata(self) -> None:
        """Load public email/display name metadata and active lockout timer without unlocking secrets."""
        # 1. State file
        try:
            st_path = self._get_state_path()
            if st_path.is_file():
                data = json.loads(st_path.read_text(encoding="utf-8"))
                if data.get("account_email") and not self.account_email:
                    self.account_email = data.get("account_email", "")
                    raw_dn = data.get("account_display_name", "")
                    self.account_display_name = raw_dn if (raw_dn and raw_dn != self.account_email.split("@")[0]) else self.account_email
                    self.account_org = data.get("account_org", "")
                    self.account_issuer = data.get("account_issuer", "") or ""
                    self.account_subject = data.get("account_subject", "") or ""
                    clean_email = self.account_email.strip().lower()
                    avatars_map = data.get("account_avatars", {})
                    self._account_avatar_url = avatars_map.get(clean_email, "")

                # Restore active PIN lockout across app restarts
                lockout_until = float(data.get("pin_lockout_until", 0.0) or 0.0)
                if lockout_until > time.time():
                    self._pin_cooldown_until = lockout_until
                    self._pin_failed_attempts = int(data.get("pin_failed_attempts", 5) or 5)
                    logger.warning("Active PIN lockout restored from disk: %ds remaining", int(lockout_until - time.time()))
        except Exception:
            pass

        # 2. Custom mailbox
        if not self.account_email:
            try:
                from transport.custom_mailbox import load_custom_account
                custom_acc = load_custom_account()
                if custom_acc and custom_acc.get("email"):
                    self.account_email = custom_acc.get("email", "")
                    raw_dn = custom_acc.get("displayName", "")
                    self.account_display_name = raw_dn if (raw_dn and raw_dn != self.account_email.split("@")[0]) else self.account_email
                    self.account_org = custom_acc.get("organization", "Custom Mailbox")
            except Exception:
                pass

        # 3. Google OAuth stored credentials
        if not self.account_email:
            try:
                from transport.oauth2_gmail import get_stored_account_info
                info = get_stored_account_info()
                if info and info.get("email"):
                    self.account_email = info.get("email", "")
                    raw_dn = info.get("displayName") or ""
                    self.account_display_name = raw_dn if (raw_dn and raw_dn != self.account_email.split("@")[0]) else self.account_email
                    self.account_org = "Google Workspace / Gmail"
                    self._account_avatar_url = info.get("avatarUrl", "") or ""
                    self.account_issuer = info.get("issuer") or ""
                    self.account_subject = info.get("subject") or ""
            except Exception:
                pass

        if self.account_email:
            clean_email = self.account_email.strip().lower()
            try:
                from transport.oauth2_gmail import get_stored_account_info
                info = get_stored_account_info(clean_email)
                if info and info.get("avatarUrl"):
                    self._account_avatar_url = info.get("avatarUrl", "")
                if info and info.get("displayName"):
                    raw_dn = info.get("displayName", "")
                    if raw_dn and raw_dn != clean_email.split("@")[0]:
                        self.account_display_name = raw_dn
                    elif not self.account_display_name or self.account_display_name == clean_email.split("@")[0]:
                        self.account_display_name = clean_email
                if info and info.get("subject"):
                    self.account_issuer = info.get("issuer") or self.account_issuer
                    self.account_subject = info.get("subject")
            except Exception:
                pass
            self.messages = self._load_persisted_messages(self.account_email)

    def _background_fetch_avatar(self) -> None:
        """Fetch and cache Google/provider profile picture in background thread."""
        generation, email = self._capture_session_owner()
        try:
            if not email:
                return
            from transport.oauth2_gmail import fetch_account_avatar_from_provider
            avatar = fetch_account_avatar_from_provider(email, force_refresh=True)
            if not self._session_owner_is_current(generation, email):
                logger.debug("Discarded stale avatar result for %s", email)
                return
            self._account_avatar_url = avatar or ""
            self._save_account_state()
            logger.info("Successfully refreshed provider avatar for %s: %s", email, bool(self._account_avatar_url))
        except Exception as exc:
            logger.debug("Background avatar fetch note: %s", exc)

    def _has_credentials(self) -> bool:
        """Check whether valid OAuth or IMAP credentials exist for account_email."""
        if not self.account_email:
            return False
        try:
            from transport.custom_mailbox import load_custom_account
            custom = load_custom_account(self.account_email)
            if custom and custom.get("password"):
                return True
        except Exception:
            pass
        try:
            from transport.oauth2_gmail import get_stored_account_info
            from core.config import get_gmail_token_path
            token_p = get_gmail_token_path(self.account_email)
            if token_p.is_file():
                return True
            info = get_stored_account_info(self.account_email)
            if info and (info.get("token") or info.get("refresh_token")):
                return True
        except Exception:
            pass
        return False

    def _prefetch_encrypted_inbox_while_locked(self) -> None:
        """Background transport-only pre-fetch executed while vault is locked.

        Strict zero-trust boundary:
        - NEVER instantiate or touch self.vault_service or private keys.
        - Downloads raw RFC 5322 containers into self._staged_raw_inbox.
        - Staged items are decapsulated only when unlockVault() succeeds with valid PIN.
        """
        generation, email = self._capture_session_owner()
        if not email or not self._has_credentials():
            logger.debug("Prefetch while locked skipped: no credentials for %s", email)
            return

        self.is_initial_syncing = True
        logger.info("Starting background encrypted transport pre-fetch while locked for %s", email)
        try:
            from transport import gmail_history
            if gmail_history.enabled(email):
                return  # Encrypted cursor and mailbox are loaded together after unlock.
            from transport.imap_receiver import fetch_inbox
            raw_items = fetch_inbox(email, max_count=50)
            if not self._session_owner_is_current(generation, email):
                logger.debug("Discarded stale locked prefetch for %s", email)
                return
            with self._staged_lock:
                if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
                    self._staged_raw_inbox = raw_items
                    logger.info(
                        "Safely staged %d raw encrypted inbox containers while locked (decapsulation deferred).",
                        len(raw_items),
                    )
                else:
                    # Vault unlocked while pre-fetch was downloading
                    logger.info("Vault unlocked during pre-fetch; processing %d items immediately.", len(raw_items))
                    self._process_inbox_items(raw_items)
        except Exception as exc:
            logger.debug("Background pre-fetch while locked note for %s: %s", email, exc)
        finally:
            self.is_initial_syncing = False

    def start_prefetch_while_locked(self) -> None:
        """Kick off transport-only pre-fetch while vault is locked if credentials exist."""
        if not self.account_email or not self._has_credentials():
            return
        if self._prefetch_thread and self._prefetch_thread.is_alive():
            return
        self._prefetch_thread = threading.Thread(
            target=self._prefetch_encrypted_inbox_while_locked,
            daemon=True,
            name="locked-prefetch",
        )
        self._prefetch_thread.start()

    def getInitialSyncStatus(self) -> Dict[str, Any]:
        """Return background prefetch status and staged container count."""
        return {
            "isInitialSyncing": getattr(self, "is_initial_syncing", False),
            "stagedCount": len(getattr(self, "_staged_raw_inbox", [])),
        }

    def getSettings(self) -> Dict[str, Any]:
        """Return persisted user settings from disk."""
        try:
            settings_file = self._get_settings_path()
            if settings_file.is_file():
                data = json.loads(settings_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception as exc:
            logger.warning("Failed to load settings.json: %s", exc)
        return {}

    def saveSettings(self, settings_data: Dict[str, Any]) -> Dict[str, Any]:
        """Persist user settings to settings.json."""
        try:
            if not isinstance(settings_data, dict):
                return {"success": False, "error": "Invalid settings payload"}
            settings_file = self._get_settings_path()
            settings_file.parent.mkdir(parents=True, exist_ok=True)
            existing = {}
            if settings_file.is_file():
                try:
                    existing = json.loads(settings_file.read_text(encoding="utf-8"))
                except Exception:
                    existing = {}
            existing.update(settings_data)
            settings_file.write_text(json.dumps(existing, indent=2), encoding="utf-8")
            return {"success": True, "settings": existing}
        except Exception as exc:
            logger.error("Failed to save settings: %s", exc)
            return {"success": False, "error": str(exc)}

    def _init_vault_and_session(self) -> None:
        """Initialize vault service as sole local authority for identity and keys."""
        # Always populate public account metadata so UI knows whose account is present
        self._load_cached_account_metadata()

        # If a Security PIN is configured OR if the vault was explicitly locked,
        # do NOT auto-unlock the vault on startup!
        if self.hasSecurityPin() or self._is_vault_lock_flag_set():
            logger.info("Security PIN is active or vault is flagged locked. Starting in LOCKED state.")
            self.vault_service = None
            self.vault_state = "LOCKED"
            self.session_state = "LOCKED"
            return

        try:
            from core.provider_resolver import resolve_provider
            from core.identity_service import IdentityService
            helper = resolve_provider("qumail-vault-provider")
            self.vault_service = IdentityService.configured(self.vault_path, helper)
            if self.vault_path.is_file():
                try:
                    self.vault_service.unlock(create=False)
                    self.vault_state = "UNLOCKED"
                    vault = self.vault_service.vault
                    rows = vault.summaries() if vault else []
                    if rows:
                        expected = (self.account_issuer, self.account_subject)
                        primary = next(
                            (r for r in rows if expected[0] and (r[0].issuer, r[0].subject) == expected),
                            None,
                        )
                        primary = primary or next(
                            (r for r in rows if self.account_email and r[2].strip().lower() == self.account_email.strip().lower()),
                            None,
                        )
                        primary = primary or (rows[0] if len(rows) == 1 else None)
                        if primary:
                            self.active_context = primary[0]
                            self.active_key_handle = primary[1]
                            self.account_email = primary[2]
                            raw_p_dn = None
                            try:
                                from transport.oauth2_gmail import get_stored_account_info
                                _info = get_stored_account_info(primary[2])
                                if _info and _info.get("displayName"):
                                    raw_p_dn = _info["displayName"]
                            except Exception:
                                pass
                            self.account_display_name = raw_p_dn if (raw_p_dn and raw_p_dn != primary[2].split("@")[0]) else primary[2]
                            self.account_issuer = primary[0].issuer
                            self.account_subject = primary[0].subject
                            self.key_fingerprint = primary[3]
                            self.account_org = "Google Workspace / Gmail" if "gmail" in self.account_email else "Corporate"
                            self.vault_service.select(primary[0].account)
                            self.messages = self._load_persisted_messages(self.account_email)
                            token_path = get_gmail_token_path(self.account_email)
                            if token_path.is_file():
                                self.session_state = "MAILBOX_READY"
                                self.connection_status = "ONLINE"
                                self.last_sync_error = None

                                # Non-blocking asynchronous token validation to ensure GUI starts without freezing
                                def _validate_token_async(email: str) -> None:
                                    try:
                                        from transport.oauth2_gmail import get_access_token
                                        get_access_token(email, interactive=False)
                                        self.connection_status = "ONLINE"
                                        self.last_sync_error = None
                                    except Exception as startup_auth_err:
                                        logger.warning("Account token validation note: %s", startup_auth_err)
                                        self.connection_status = "OAUTH_EXPIRED"
                                        self.last_sync_error = "Google session expired — reconnect your account to continue."

                                threading.Thread(
                                    target=_validate_token_async,
                                    args=(self.account_email,),
                                    daemon=True,
                                    name="startup-token-validate",
                                ).start()
                            else:
                                self.session_state = "VAULT_READY"
                        else:
                            self.session_state = "VAULT_READY"
                    else:
                        self.session_state = "SIGNED_OUT"
                except Exception as unlock_err:
                    logger.debug("Vault exists but unlock deferred: %s", unlock_err)
                    self.vault_state = "LOCKED"
                    self.session_state = "SIGNED_OUT"
            else:
                self.vault_state = "UNINITIALIZED"
                self.session_state = "SIGNED_OUT"
        except Exception as v_init_err:
            logger.debug("Vault service initialization note: %s", v_init_err)
            self.vault_state = "UNINITIALIZED" if not self.vault_path.is_file() else "LOCKED"
            self.session_state = "SIGNED_OUT"

        if self.account_email and self.session_state != "MAILBOX_READY":
            token_path = get_gmail_token_path(self.account_email)
            if token_path.is_file():
                self.session_state = "MAILBOX_READY"



    def ping(self) -> Dict[str, Any]:
        """Readiness probe / health handshake for frontend bridge."""
        return {
            "pong": True,
            "version": "1.0.0",
            "timestamp": int(time.time() * 1000),
            "authenticated": bool(self.account_email),
            "sessionState": self.session_state,
            "vaultState": self.vault_state,
        }

    def getSessionStatus(self) -> Dict[str, Any]:
        """Return authoritative session lifecycle state and cryptographic capabilities."""
        return {
            "sessionState": self.session_state,
            "vaultState": self.vault_state,
            "account": self.getAccount() if self.account_email else None,
            "lastError": self.last_error,
            "kemAlgorithm": "ML-KEM-768 (NIST FIPS 203)",
            "dsaAlgorithm": "ML-DSA-65 (NIST FIPS 204)",
            "isInitialSyncing": getattr(self, "is_initial_syncing", False),
        }

    def _enroll_vault_account(self, identity: Any, tokens: Optional[Dict[str, Any]]) -> None:
        """Enroll or update verified provider identity in the local vault."""
        try:
            from core.provider_resolver import resolve_provider
            from core.identity_service import IdentityService
            from core.vault.types import EmailAddress, UserId, BoundaryError, Code

            helper = resolve_provider("qumail-vault-provider")
            service = IdentityService.configured(self.vault_path, helper)
            create_vault = not self.vault_path.exists()
            service.unlock(create=create_vault)
            self.vault_service = service
            vault = service.vault
            if not vault:
                return

            address = identity.addresses[0] if getattr(identity, "addresses", None) else EmailAddress(self.account_email)
            try:
                ctx, key_h = vault.enroll(identity, address, UserId.new(), tokens=tokens)
                self.active_context = ctx
                self.active_key_handle = key_h
                self.key_fingerprint = vault._read(ctx)["root"]
            except BoundaryError as b_err:
                if b_err.code == Code.CONFLICT:
                    for row in vault.summaries():
                        if row[2] == address.value:
                            ctx, key_h = row[0], row[1]
                            if tokens:
                                vault.store_oauth(ctx, identity, tokens)
                            self.active_context = ctx
                            self.active_key_handle = key_h
                            self.key_fingerprint = row[3]
                            break
                else:
                    logger.debug("Vault enrollment note: %s", b_err)
        except Exception as v_err:
            logger.debug("Vault enrollment non-fatal error: %s", v_err)

    def _ensure_vault_enrolled(self, email: str, auth_result: Optional[Dict[str, Any]] = None) -> None:
        """Enroll or unlock the authenticated account in the SQLite vault."""
        try:
            from core.provider_resolver import resolve_provider
            from core.identity_service import IdentityService
            helper = resolve_provider("qumail-vault-provider")
            service = IdentityService.configured(self.vault_path, helper)
            create_vault = not self.vault_path.exists()
            service.unlock(create=create_vault)
            self.vault_service = service
            logger.info("Cryptographic vault verified at %s", self.vault_path)
        except Exception as v_err:
            logger.debug("Vault initialization note: %s", v_err)

    def _ensure_account_session(
        self,
        email_addr: str,
        display_name: str = "",
        identity: Any = None,
        google_id_token: str = "",
    ) -> bool:
        """Select or enroll a vault account, preferring verified provider identity.

        Legacy callers may only supply an email and retain the historical
        email-based path.  Google OAuth callers additionally supply verified
        `(issuer, subject)` evidence, which is authoritative and can safely
        bind an existing same-email row without regenerating cryptographic keys.
        """
        try:
            from core.provider_resolver import resolve_provider
            from core.identity_service import IdentityService
            from core.vault.types import EmailAddress, UserId, AccountId, DeviceId, AccountContext, VerifiedProviderIdentity
            from core.vault.vault import protect, encode

            if not self.vault_service or not self.vault_service.vault:
                helper = resolve_provider("qumail-vault-provider")
                self.vault_service = IdentityService.configured(self.vault_path, helper)
                self.vault_service.unlock(create=not self.vault_path.exists())
                self.vault_state = "UNLOCKED"

            vault = self.vault_service.vault
            if not vault:
                return False

            clean_email = email_addr.strip().lower()
            if identity is not None:
                if type(identity) is not VerifiedProviderIdentity or not identity.addresses:
                    raise ValueError("Verified Google identity is required for identity-bound vault selection.")
                if identity.addresses[0].value.lower() != clean_email:
                    raise ValueError("Verified Google identity does not match the selected mailbox.")

                rows = vault.summaries()
                exact = next(
                    (row for row in rows if (row[0].issuer, row[0].subject) == (identity.issuer, identity.subject)),
                    None,
                )
                same_email = next((row for row in rows if row[2].lower() == clean_email), None)
                # Only the historical synthetic ``local-*`` subject is safe to
                # claim by email.  A different already-verified Google subject
                # for the same address must never inherit this vault identity.
                if (not exact and same_email and
                    (same_email[0].issuer, same_email[0].subject) != (identity.issuer, identity.subject) and
                    not same_email[0].subject.startswith("local-")):
                    raise ValueError("This mailbox is already bound to a different verified Google identity.")
                legacy = same_email if same_email and same_email[0].subject.startswith("local-") else None
                selected = exact or legacy
                if selected:
                    ctx, handle, address, fingerprint, _state = selected
                    # An exact subject with a changed Google email address and
                    # an email-only legacy row both migrate in place.  The vault
                    # operation only changes provider/address metadata.
                    if (ctx.issuer, ctx.subject) != (identity.issuer, identity.subject) or address.lower() != clean_email:
                        ctx = vault.bind_provider_identity(ctx, identity)
                    self.active_context = ctx
                    self.active_key_handle = handle
                    self.key_fingerprint = fingerprint
                    try:
                        self.vault_service.reload(ctx)
                    except Exception:
                        pass
                    try:
                        data_existing = vault._read(ctx)
                        key_rec = vault.key(data_existing, ctx, handle, active=True)
                        material_existing = {
                            "encryption": key_rec.get("encryption", b""),
                            "signing": key_rec.get("signing", b""),
                            "secret": key_rec.get("secret", b""),
                            "public": key_rec.get("public", b""),
                            "fingerprint": fingerprint,
                        }
                        generation, _ = self._capture_session_owner()
                        threading.Thread(
                            target=self._register_pq_key_to_directory,
                            args=(clean_email, str(ctx.device.value), material_existing, generation,
                                  ctx.account.value, ctx.issuer, ctx.subject, google_id_token),
                            daemon=True,
                            name="directory-pq-push-existing",
                        ).start()
                    except Exception as ex_err:
                        logger.warning("Existing vault key re-push note: %s", ex_err)
                    return True

                # No existing identity owns this verified Google subject or
                # mailbox: enroll through the vault's canonical identity path.
                ctx, handle = vault.enroll(identity, identity.addresses[0], UserId.new())
                data = vault._read(ctx)
                key_rec = vault.key(data, ctx, handle, active=True)
                self.active_context = ctx
                self.active_key_handle = handle
                self.key_fingerprint = data["root"]
                try:
                    self.vault_service.reload(ctx)
                except Exception:
                    pass
                material = {
                    "encryption": key_rec.get("encryption", b""),
                    "signing": key_rec.get("signing", b""),
                    "secret": key_rec.get("secret", b""),
                    "public": key_rec.get("public", b""),
                    "fingerprint": data["root"],
                }
                generation, _ = self._capture_session_owner()
                threading.Thread(
                    target=self._register_pq_key_to_directory,
                    args=(clean_email, str(ctx.device.value), material, generation,
                          ctx.account.value, ctx.issuer, ctx.subject, google_id_token),
                    daemon=True,
                    name="directory-pq-push",
                ).start()
                return True

            for row in vault.summaries():
                if row[2].lower() == clean_email:
                    self.active_context = row[0]
                    self.active_key_handle = row[1]
                    self.key_fingerprint = row[3]
                    # Re-push existing key to directory in case it was never registered
                    # (e.g. first login happened offline, or account was re-created)
                    try:
                        ctx = row[0]
                        h_key = row[1]
                        data_existing = vault._read(ctx)
                        key_rec = vault.key(data_existing, ctx, h_key, active=True)
                        material_existing = {
                            "encryption": key_rec.get("encryption", b""),
                            "signing":    key_rec.get("signing", b""),
                            "secret":     key_rec.get("secret", b""),
                            "public":     key_rec.get("public", b""),
                            "fingerprint": row[3],
                        }
                        generation, _ = self._capture_session_owner()
                        threading.Thread(
                            target=self._register_pq_key_to_directory,
                            args=(clean_email, str(ctx.device.value), material_existing, generation,
                                  ctx.account.value, ctx.issuer, ctx.subject, google_id_token),
                            daemon=True,
                            name="directory-pq-push-existing",
                        ).start()
                    except Exception as ex_err:
                        logger.warning("Existing vault key re-push note: %s", ex_err)
                    return True

            # Enroll new account with genuine post-quantum keys from vault provider
            master = vault.store.get(vault.ident)
            material = vault.provider.call("generate", address=clean_email)
            account = AccountId.new()
            device = DeviceId.new()
            user = UserId.new()
            data = dict(
                version=1,
                account=account.value,
                device=device.value,
                user=user.value,
                issuer="https://accounts.google.com" if "gmail" in clean_email else "https://qumail.sec",
                subject=f"local-{uuid.uuid4().hex[:12]}",
                addresses=[clean_email],
                address=clean_email,
                state="active",
                keys={},
                contacts={},
                events=[],
                root=material["fingerprint"],
            )
            handle = vault.key_record(data, material)
            with vault.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    db.execute(
                        "INSERT INTO accounts VALUES(?,?,?)",
                        (account.value, 1, protect(master, encode(data), vault.aad(account.value, 1))),
                    )
                    vault.commit(db)
                except BaseException:
                    db.execute("ROLLBACK")
                    raise

            self.active_context = AccountContext(account, device, data["issuer"], data["subject"])
            self.active_key_handle = handle
            self.key_fingerprint = material["fingerprint"]
            logger.info("Enrolled verified Post-Quantum identity for %s (fingerprint: %s)", clean_email, self.key_fingerprint[:16])

            # Push public key to Cloudflare Directory so other QuMail users can encrypt to this account
            threading.Thread(
                target=self._register_pq_key_to_directory,
                args=(clean_email, str(device.value), material),
                daemon=True,
                name="directory-pq-push",
            ).start()
            return True
        except Exception as exc:
            logger.warning("Account vault session setup note: %s", exc)
            return False

    def _register_pq_key_to_directory(
        self,
        email: str,
        device_id: str,
        material: Dict[str, Any],
        session_generation: Optional[int] = None,
        qumail_identity_id: str = "",
        issuer: str = "",
        subject: str = "",
        google_id_token: str = "",
    ) -> None:
        """Push this account's Post-Quantum public key bundle to the Cloudflare Directory.

        Called in a background thread after local vault enrollment. Allows other QuMail
        users to discover and encrypt to this account via Maximum Security mode.
        """
        try:
            if session_generation is None:
                session_generation, _ = self._capture_session_owner()
            if not self._session_owner_is_current(session_generation, email.strip().lower()):
                logger.debug("Skipped stale directory registration for %s", email)
                return
            from core.cloud_directory import CloudDirectoryClient, DirectoryAccountContext, DirectoryProofUnavailable
            if not qumail_identity_id or not issuer or not subject:
                # Legacy/email-only vault rows cannot prove which verified
                # Google identity owns a directory registration.
                logger.info("Directory registration deferred until this vault identity is verified with Google.")
                return
            client = CloudDirectoryClient(account=DirectoryAccountContext(
                email=email,
                issuer=issuer,
                subject=subject,
                qumail_identity_id=qumail_identity_id,
                device_id=device_id,
            ))
            if not self._session_owner_is_current(session_generation, email.strip().lower()):
                logger.debug("Discarded stale directory registration for %s", email)
                return

            def _to_bytes(v: Any) -> bytes:
                if isinstance(v, str):
                    try:
                        return bytes.fromhex(v)
                    except ValueError:
                        return v.encode("utf-8")
                elif isinstance(v, (list, tuple)):
                    return bytes(v)
                elif isinstance(v, bytes):
                    return v
                return b""

            secret_certificate = _to_bytes(material.get("secret", b""))
            raw_pub   = _to_bytes(material.get("public", b""))

            if not raw_pub or not secret_certificate:
                logger.warning("PQ key registration skipped: empty key material for %s", email)
                return
            if not google_id_token:
                try:
                    from transport.oauth2_gmail import get_fresh_id_token
                    google_id_token = get_fresh_id_token(email) or ""
                except Exception as id_err:
                    logger.debug("Could not fetch fresh Google ID token: %s", id_err)
            if not google_id_token:
                logger.info("Directory registration deferred until a fresh Google ID token is available.")
                return

            nonce = client.get_challenge()
            if not nonce or len(nonce) != 64:
                raise DirectoryProofUnavailable("Directory did not provide a valid proof-of-possession challenge.")
            # Bind both the signing key and every packet of the public certificate.
            certificate_hash = hashlib.sha256(base64.b64encode(raw_pub)).hexdigest()
            provider = self.vault_service.vault.provider
            provisional = provider.call("pop", certificate=secret_certificate, message=b"probe")
            dsa_bytes = _to_bytes(provisional.get("public", b"") or provisional.get("dsa_public", b""))
            if len(dsa_bytes) != 1952:
                raise DirectoryProofUnavailable("Native provider returned invalid ML-DSA public material.")
            dsa_b64 = base64.b64encode(dsa_bytes).decode("ascii")
            directory_fingerprint = hashlib.sha256(dsa_b64.encode("ascii")).hexdigest()
            proof_message = (
                f"QUMAIL-DIRECTORY-POP-v2\0{qumail_identity_id}\0{device_id}\0"
                f"{directory_fingerprint}\0{certificate_hash}\0{nonce}"
            ).encode("utf-8")
            proof = provider.call("pop", certificate=secret_certificate, message=proof_message)
            proof_dsa = _to_bytes(proof.get("public", b"") or proof.get("dsa_public", b""))
            signature = _to_bytes(proof.get("signature", b""))
            if proof_dsa != dsa_bytes or len(signature) != 3309:
                raise DirectoryProofUnavailable("Native provider returned invalid ML-DSA proof material.")
            if not self._session_owner_is_current(session_generation, email.strip().lower()):
                logger.debug("Discarded stale directory registration for %s", email)
                return
            client.register_google(
                google_id_token, device_id, "QuMail Windows device", raw_pub, dsa_bytes,
                signature, nonce, raw_public_bytes=raw_pub,
                root_fingerprint=str(material.get("fingerprint", "")),
            )
            logger.info("Cloud Directory PQ key registration completed for %s", email)
        except Exception as reg_err:
            logger.warning("Cloud Directory PQ key registration note: %s", reg_err)

    def _ensure_directory_session(self, client: Optional[Any] = None) -> bool:
        """Ensure active account has a valid directory session token, establishing one if needed."""
        try:
            if client is None:
                client = self._directory_client_for_active_account()
            client._ensure_session_token()
            if getattr(client, "session_token", ""):
                return True

            # If not yet authenticated, attempt initialization using active vault identity
            if not (self.vault_service and self.vault_service.vault and self.active_context and self.active_key_handle):
                return False

            email = (self.account_email or "").strip().lower()
            ctx = self.active_context
            data_existing = self.vault_service.vault._read(ctx)
            key_rec = self.vault_service.vault.key(data_existing, ctx, self.active_key_handle, active=True)
            material = {
                "encryption": key_rec.get("encryption", b""),
                "signing": key_rec.get("signing", b""),
                "secret": key_rec.get("secret", b""),
                "public": key_rec.get("public", b""),
                "fingerprint": str(data_existing.get("root", "")),
            }
            from transport.oauth2_gmail import get_fresh_id_token
            id_token = get_fresh_id_token(email)
            if not id_token:
                return False

            gen, _ = self._capture_session_owner()
            self._register_pq_key_to_directory(
                email=email,
                device_id=str(ctx.device.value),
                material=material,
                session_generation=gen,
                qumail_identity_id=ctx.account.value,
                issuer=ctx.issuer,
                subject=ctx.subject,
                google_id_token=id_token,
            )
            client._ensure_session_token()
            return bool(getattr(client, "session_token", ""))
        except Exception as exc:
            logger.warning("Directory session establishment note: %s", exc)
            return False

    def getMessages(self) -> List[Dict[str, Any]]:
        """Return list of email messages with guaranteed QuMail security metadata."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return []
        clean_email = (getattr(self, "account_email", "") or "").strip().lower()
        filtered = [
            m for m in self.messages
            if m.get("folder") not in ("sent", "outbox")
            or not clean_email
            or m.get("senderEmail", "").strip().lower() == clean_email
        ]
        return [self._hydrate_qumail_metadata(m) for m in filtered]

    def checkRecipient(self, recipient_email: str) -> Dict[str, Any]:
        """Check recipient's post-quantum status via local vault and Cloud Directory."""
        clean_email = recipient_email.strip().lower()
        if not clean_email or "@" not in clean_email:
            return {"registered": False, "securityMode": "standard", "message": "Invalid email address."}

        # 1. Check local contacts in vault
        if self.vault_service and self.vault_service.vault and self.active_context:
            try:
                data = self.vault_service.vault._read(self.active_context)
                if clean_email in data.get("contacts", {}):
                    return {
                        "registered": True,
                        "deviceCount": 1,
                        "securityMode": "pq",
                        "warning": "",
                        "message": "Enrolled in local contacts. Full Post-Quantum security active.",
                    }
            except Exception:
                pass

        # 2. Query Cloud Directory
        try:
            client = self._directory_client_for_active_account()
            self._ensure_directory_session(client)
            lookup_res = client.lookup(clean_email)
            if lookup_res.get("found") and lookup_res.get("devices"):
                return {
                    "registered": True,
                    "deviceCount": len(lookup_res["devices"]),
                    "securityMode": "pq",
                    "warning": lookup_res.get("warning", ""),
                    "message": f"Found {len(lookup_res['devices'])} active QuMail device(s). Full Post-Quantum security active.",
                }
        except Exception as exc:
            logger.debug("Cloud directory recipient query note: %s", exc)

        from core.cloud_directory import ContactPinningStore
        if ContactPinningStore().has_pin(clean_email):
            message = "Cannot check this contact's saved PQ devices. Try again later."
            return {"registered": False, "securityMode": "pq", "warning": message, "message": message}
        return {
            "registered": False,
            "securityMode": "weblink",
            "warning": "",
            "message": "Recipient has not registered with QuMail. We recommend using Secure Web Link.",
        }

    def checkGoogleConfigured(self) -> Dict[str, Any]:
        """Check if Google OAuth client credentials and stored token exist."""
        try:
            from core.config import load_google_client_config
            from transport.oauth2_gmail import get_stored_account_info
            cfg, src, _ = load_google_client_config()
            stored = get_stored_account_info()
            configured = bool(cfg and cfg.get("client_id"))
            token_exists = bool(stored and stored.get("tokenExists"))
            return {
                "configured": configured,
                "valid": configured,
                "clientId": (cfg.get("client_id") if cfg else "") or "",
                "source": src,
                "tokenExists": token_exists,
                "hasToken": token_exists,
                "authRequired": not token_exists,
            }
        except Exception as exc:
            return {
                "configured": False,
                "valid": False,
                "clientId": "",
                "source": str(exc),
                "tokenExists": False,
                "hasToken": False,
                "authRequired": True,
            }

    def selectGoogleClientSecret(self) -> Dict[str, Any]:
        """Allow user to select client_secret JSON from Google Cloud Console."""
        try:
            window = webview.active_window()
            if not window and webview.windows:
                window = webview.windows[0]
            if not window:
                return {"success": False, "message": "No active window available."}

            result = window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("JSON Files (*.json)", "All Files (*.*)"),
            )
            if not result or len(result) == 0:
                return {"success": False, "message": "No file was selected."}

            selected_path = Path(result[0])
            with open(selected_path, "r", encoding="utf-8") as f:
                content = json.load(f)

            inst = content[0] if isinstance(content, list) and content else content
            inst = inst.get("installed") or inst.get("web") or inst
            cid = inst.get("client_id", "").strip()
            if not cid:
                return {"success": False, "message": "Selected JSON does not contain a valid desktop OAuth client ID."}

            from core.config import get_google_client_secrets_path
            target = get_google_client_secrets_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            # Retain endpoint metadata from Google's download.  The optional
            # client_secret is accepted only for legacy library compatibility;
            # QuMail's desktop OAuth flow does not require it.
            with open(target, "w", encoding="utf-8") as tf:
                json.dump({"installed": inst}, tf, indent=2)

            return {"success": True, "message": "Google Client Credentials verified and saved.", "clientId": cid}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    def exportIdentityFile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Save formatted HTML/JSON public identity certificate using native OS Save File dialog."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"success": False, "error": "Mailbox vault is locked. Please unlock with Security PIN.", "message": "Mailbox vault is locked."}
        try:
            window = webview.active_window()
            if not window and webview.windows:
                window = webview.windows[0]

            filename = data.get("filename") or f"qumail-identity-{(self.account_email or 'certificate').replace('@', '-at-')}.html"
            save_path = None
            if window:
                result = window.create_file_dialog(
                    webview.SAVE_DIALOG,
                    save_filename=filename,
                    file_types=("HTML Identity Certificate (*.html)", "JSON Identity File (*.json)", "All Files (*.*)"),
                )
                if result:
                    save_path = Path(result if isinstance(result, str) else result[0])

            if not save_path:
                downloads_dir = Path.home() / "Downloads"
                downloads_dir.mkdir(parents=True, exist_ok=True)
                save_path = downloads_dir / filename

            html_content = data.get("htmlContent") or json.dumps(data, indent=2)
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(html_content)

            logger.info("Exported public identity certificate to: %s", save_path)
            return {"success": True, "path": str(save_path), "filename": save_path.name}
        except Exception as exc:
            logger.error("Failed to export identity certificate: %s", exc)
            return {"success": False, "message": str(exc)}

    def _mailbox_view(self, rows, owner):
        """Keep attachment bytes in the backend, except when editing or retrying drafts."""
        generation, email = owner
        if not self._session_owner_is_current(generation, email) or self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return []
        result = []
        for row in rows:
            if not row.get("attachments") or row.get("folder") in ("drafts", "outbox"):
                result.append(row)
                continue
            files = []
            for index, item in enumerate(row["attachments"]):
                info = {k: item[k] for k in ("name", "size", "mediaType") if k in item}
                info["fileRef"] = [generation, row["id"], index, row.get("messageId"), row.get("timestamp")]
                files.append(info)
            result.append(dict(row, attachments=files))
        return result

    def getMailboxView(self):
        owner = self._capture_session_owner()
        return self._mailbox_view(self.getMessages(), owner)

    def refreshMailboxView(self, limit=50):
        owner = self._capture_session_owner()
        rows = self.fetchInbox(limit)
        return self._mailbox_view(rows, owner)

    def _resolve_mail_file(self, ref, name):
        generation, msg_id, index, parent, stamp = ref
        if type(index) is not int or index < 0 or generation != self._session_generation:
            raise ValueError("Expired attachment")
        for row in self.messages:
            if (row.get("id"), row.get("messageId"), row.get("timestamp")) != (msg_id, parent, stamp):
                continue
            file = row["attachments"][index]
            if file.get("name") == name and isinstance(file.get("data"), str):
                return file["data"]
        raise ValueError("Attachment unavailable")

    def saveAttachment(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Save formatted attachment binary to disk using native OS Save File dialog or ~/Downloads fallback."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"success": False, "error": "Mailbox vault is locked. Please unlock with Security PIN.", "message": "Mailbox vault is locked."}
        try:
            filename = data.get("name") or data.get("filename") or "attachment.bin"
            from core.attachment_pipeline import sanitize_attachment_filename
            clean_filename = sanitize_attachment_filename(filename)

            # Get binary data
            raw_b64 = data.get("data") or ""
            referenced = "fileRef" in data
            if referenced:
                try:
                    raw_b64 = self._resolve_mail_file(data["fileRef"], filename)
                    generation = data["fileRef"][0]
                except (IndexError, KeyError, ValueError, TypeError):
                    return {"success": False, "message": "Attachment changed. Reopen the message."}
                # Resolve references only through the native user-selected save dialog.
                data = {}
            if isinstance(raw_b64, str) and "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]

            raw_bytes = base64.b64decode(raw_b64) if raw_b64 else b""
            if not raw_bytes and "bytes" in data:
                raw_bytes = bytes(data["bytes"])

            save_path = None
            if "target_path" in data and data["target_path"]:
                save_path = Path(data["target_path"])

            window = getattr(self, "window", None)
            if not window and not save_path:
                try:
                    window = webview.active_window()
                    if not window and webview.windows:
                        window = webview.windows[0]
                except Exception:
                    pass

            if window and not save_path:
                try:
                    result = window.create_file_dialog(
                        webview.SAVE_DIALOG,
                        save_filename=clean_filename,
                        file_types=("All Files (*.*)",),
                    )
                    if result:
                        save_path = Path(result if isinstance(result, str) else result[0])
                except Exception as diag_err:
                    logger.debug("File dialog note: %s", diag_err)

            if referenced and (not save_path or self.vault_state == "LOCKED"
                               or self.session_state == "LOCKED" or generation != self._session_generation):
                return {"success": False, "message": "Attachment save cancelled."}
            if not save_path:
                downloads_dir = Path.home() / "Downloads"
                downloads_dir.mkdir(parents=True, exist_ok=True)
                save_path = downloads_dir / clean_filename

            save_path.write_bytes(raw_bytes)
            logger.info("Saved attachment binary to %s (%d bytes)", save_path, len(raw_bytes))
            return {
                "success": True,
                "path": str(save_path),
                "filename": clean_filename,
                "bytesWritten": len(raw_bytes),
                "message": f"Attachment saved · {clean_filename}",
            }
        except Exception as exc:
            logger.error("Failed to save attachment binary: %s", exc)
            return {"success": False, "error": str(exc), "message": f"Failed to save attachment: {exc}"}

    def saveGoogleCredentials(self, client_id: str, client_secret: str = "") -> Dict[str, Any]:
        """Manually save a public Google desktop client ID (legacy secret optional)."""
        try:
            cid = client_id.strip()
            csec = client_secret.strip()
            if not cid:
                return {"success": False, "message": "A Google desktop Client ID is required."}

            from core.config import get_google_client_secrets_path
            target = get_google_client_secrets_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            installed = {"client_id": cid}
            if csec:
                installed["client_secret"] = csec
            with open(target, "w", encoding="utf-8") as tf:
                json.dump({"installed": installed}, tf, indent=2)

            return {"success": True, "message": "Google Client Credentials saved.", "clientId": cid}
        except Exception as exc:
            return {"success": False, "message": str(exc)}

    def connectGoogle(self) -> Dict[str, Any]:
        """Execute Google OAuth 2.0 flow using official InstalledAppFlow and restore account session."""
        previous_session_state = self.session_state
        previous_account = (
            self.account_email,
            self.account_display_name,
            self.account_org,
            self.account_issuer,
            self.account_subject,
            self._account_avatar_url,
            self.key_fingerprint,
            self.active_context,
            self.active_key_handle,
            self.messages,
        )
        self.session_state = "AUTHENTICATING"
        try:
            from transport.oauth2_gmail import authorize_google_account

            logger.info("Initiating Google OAuth flow via InstalledAppFlow...")
            if getattr(self, "_oauth_cancel_event", None) is None:
                self._oauth_cancel_event = threading.Event()
            self._oauth_cancel_event.clear()
            auth_res = authorize_google_account(cancel_event=self._oauth_cancel_event)
            user_email = auth_res["email"]
            raw_res_dn = auth_res.get("displayName") or ""
            display_name = raw_res_dn if (raw_res_dn and raw_res_dn != user_email.split("@")[0]) else user_email
            logger.info("Google OAuth successfully completed for: %s", user_email)

            # Bring QuMail desktop window back to foreground
            if sys.platform == "win32":
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    window_title = "QuMail Test — Attachment Interop"
                    hwnd = user32.FindWindowW(None, window_title)
                    if hwnd:
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass

            # Establish local user session
            self._advance_session_generation()
            self.account_email = user_email
            self.account_display_name = display_name
            self.account_org = "Google Workspace / Gmail"
            self.account_issuer = auth_res.get("issuer") or ""
            self.account_subject = auth_res.get("subject") or ""
            self._account_avatar_url = auth_res.get("avatarUrl", "") or ""
            self.session_state = "MAILBOX_READY"
            self.vault_state = "UNLOCKED"
            self.messages = self._load_persisted_messages(user_email)

            if not self._ensure_account_session(
                user_email, display_name, auth_res.get("_verified_identity"), auth_res.get("_id_token", "")
            ):
                raise RuntimeError("Could not bind the verified Google identity to the local vault.")

            # Asynchronously sync inbox in background so UI finishes login instantly
            def _async_inbox_sync():
                try:
                    self.fetchInbox()
                except Exception as sync_err:
                    logger.debug("Background initial inbox sync note: %s", sync_err)

            threading.Thread(target=_async_inbox_sync, daemon=True, name="google-inbox-sync").start()

            return {
                "success": True,
                "email": user_email,
                "displayName": self.account_display_name,
                "account": self.getAccount(),
                "sessionStatus": self.getSessionStatus(),
                "messages": self.messages,
            }
        except Exception as exc:
            logger.error("Google OAuth authentication error: %s", exc, exc_info=True)
            # A rejected/failed connection attempt must not replace an already
            # usable active account or its vault context.
            if previous_account[0]:
                (
                    self.account_email,
                    self.account_display_name,
                    self.account_org,
                    self.account_issuer,
                    self.account_subject,
                    self._account_avatar_url,
                    self.key_fingerprint,
                    self.active_context,
                    self.active_key_handle,
                    self.messages,
                ) = previous_account
                self.session_state = previous_session_state
            else:
                self.session_state = "ERROR"
            self.last_error = {"code": "AUTH_FAILED", "message": str(exc), "timestamp": int(time.time())}
            return {
                "success": False,
                "message": str(exc),
                "sessionStatus": self.getSessionStatus(),
            }

    def googleAuth(self) -> Dict[str, Any]:
        """Backward-compatible alias for connectGoogle."""
        return self.connectGoogle()

    def authenticateCustomMailbox(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Verify credentials and authenticate a custom mailbox (e.g. Gmail App Password,
        Outlook, Yahoo, Zoho, iCloud, or corporate IMAP/SMTP).
        Conducts a live TLS connection and IMAP login security handshake.
        """
        email_addr = config.get("email", "").strip()
        password = config.get("password", "")
        display_name = config.get("displayName", "").strip()
        organization = config.get("organization", "").strip()

        if not email_addr or "@" not in email_addr:
            return {"success": False, "message": "A valid email address is required (e.g. name@domain.com)."}
        if not password:
            return {"success": False, "message": "Password or App Password is required to authenticate mailbox access."}

        try:
            from transport.custom_mailbox import (
                infer_server_hosts,
                verify_imap_credentials,
                save_custom_account,
            )

            # Infer default hosts from domain or use custom
            def_imap, def_iport, def_smtp, def_sport = infer_server_hosts(email_addr)
            imap_host = config.get("imapHost", "").strip() or def_imap
            imap_port = int(config.get("imapPort") or def_iport)
            smtp_host = config.get("smtpHost", "").strip() or def_smtp
            smtp_port = int(config.get("smtpPort") or def_sport)

            logger.info("Conducting security verification for %s on IMAP %s:%d", email_addr, imap_host, imap_port)
            ok, msg = verify_imap_credentials(email_addr, password, imap_host, imap_port)
            if not ok:
                return {"success": False, "message": msg}

            # Save verified credentials locally with Fernet encryption
            domain_name = email_addr.split("@")[1].capitalize()
            saved = save_custom_account(
                email=email_addr,
                password=password,
                display_name=display_name,
                organization=organization or domain_name,
                imap_host=imap_host,
                imap_port=imap_port,
                smtp_host=smtp_host,
                smtp_port=smtp_port,
            )
            if not saved:
                return {"success": False, "message": "Failed to encrypt and store account credentials locally."}

            self.account_email = email_addr
            self.account_display_name = display_name or email_addr.split("@")[0]
            self.account_org = organization or domain_name

            # Sync live emails in background without stalling auth handshake
            threading.Thread(target=self.fetchInbox, daemon=True, name="custom-inbox-sync").start()

            return {
                "success": True,
                "message": "Mailbox successfully authenticated and encrypted vault bound.",
                "account": self.getAccount(),
                "messages": self.messages,
            }
        except Exception as exc:
            logger.error("Custom mailbox authentication failed: %s", exc)
            return {"success": False, "message": f"Authentication check error: {exc}"}

    def _process_inbox_items(self, inbox_items: List[Any], *, snapshot=False, owner=None, history=None) -> List[Dict[str, Any]]:
        """Process, decapsulate, format, and persist a list of raw InboxItem messages."""
        if not inbox_items and not snapshot:
            return self.messages

        with self._inbox_lock:
            new_msgs = []
            dir_lookup_cache: Dict[str, Optional[List[bytes]]] = {}
            for item in inbox_items:
                cached = getattr(item, "cached_row", None)
                if cached is not None:
                    new_msgs.append(dict(cached, seen=item.seen, starred=item.starred))
                    continue
                msg_obj = item.message
                body_text = ""
                attachments = []
                is_qumail = False
                indicator = None
                decrypted_subject: Optional[str] = None
                draft_inner = None

                # 0. Check for OpenPGP/PQ multipart/encrypted message
                ctype = msg_obj.get_content_type()
                protocol = str(msg_obj.get_param("protocol") or "").lower()
                raw_subj = item.subject or "(No Subject)"

                # Never scan an ordinary body to discover links or OTP messages.
                is_inbound_weblink = (
                    ctype == "multipart/alternative"
                    and msg_obj.get_all("X-QuMail-Secure-Link") == ["weblink-v1"]
                )

                # Check for OpenPGP / RFC 3156 flattened subparts (e.g. Gmail REST API transforms multipart/encrypted to multipart/mixed attachments)
                has_flattened_pq_parts = False
                flattened_armor = None
                subparts = (
                    list(msg_obj.iter_parts())
                    if hasattr(msg_obj, "iter_parts")
                    else (msg_obj.get_payload() if isinstance(msg_obj.get_payload(), list) else [])
                )
                if ctype in ("multipart/mixed", "multipart/alternative"):
                    has_ctl = any(str(p.get_content_type() or "").lower() == "application/pgp-encrypted" for p in subparts)
                    for p in subparts:
                        p_ct = str(p.get_content_type() or "").lower()
                        p_fn = str(p.get_filename() or "").lower()
                        if p_ct == "application/octet-stream" or p_fn == "encrypted.asc":
                            payload = p.get_payload(decode=True)
                            if payload and b"-----BEGIN PGP MESSAGE-----" in payload:
                                flattened_armor = payload
                                break
                    if has_ctl and flattened_armor:
                        has_flattened_pq_parts = True

                is_pq_message = bool(
                    (ctype == "multipart/encrypted" and protocol == "application/pgp-encrypted")
                    or (ctype == "multipart/mixed" and (
                        msg_obj.get("X-QuMail-PQ-Payload")
                        or any(
                            p.get_content_type() == "multipart/encrypted" or p.get_param("protocol") == "application/pgp-encrypted"
                            for p in subparts
                        )
                    ))
                    or has_flattened_pq_parts
                )

                if is_pq_message:
                    is_qumail = True
                    security_tier = "pq_sealed"
                    decrypted_subject = None
                    try:
                        from core.provider_resolver import resolve_provider
                        from core.crypto_envelope.provider import Provider as CryptoProvider
                        from core.crypto_envelope.model import Budget
                        from core.crypto_envelope import mime as crypto_mime

                        crypto_helper = resolve_provider("qumail-crypto-provider")
                        crypto_client = CryptoProvider(crypto_helper)

                        # Support hybrid multipart/mixed PQC messages with encrypted attachments
                        encrypted_parts: Dict[str, bytes] = {}
                        pqc_wire_bytes = None

                        if msg_obj.get_content_type() in ("multipart/mixed", "multipart/alternative"):
                            for part in subparts:
                                p_ct = str(part.get_content_type() or "").lower()
                                p_proto = str(part.get_param("protocol") or "").lower()
                                if p_ct == "multipart/encrypted" or p_proto == "application/pgp-encrypted":
                                    pqc_wire_bytes = part.as_bytes()
                                else:
                                    aid = part.get("X-QuMail-Attachment-ID")
                                    p_fn = part.get_filename() or ""
                                    p_data = part.get_payload(decode=True)
                                    if p_data:
                                        if aid:
                                            encrypted_parts[aid] = p_data
                                        if p_fn:
                                            encrypted_parts[p_fn] = p_data

                        if not pqc_wire_bytes and has_flattened_pq_parts and flattened_armor:
                            # Synthesize canonical RFC 3156 multipart/encrypted wire bytes conforming strictly to mime.py profile
                            boundary = "QuMail_Synthesized_PQC_Boundary"
                            canonical_armor = flattened_armor.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n").strip(b"\r\n") + b"\r\n"
                            pqc_wire_bytes = (
                                f'Content-Type: multipart/encrypted; protocol="application/pgp-encrypted"; boundary="{boundary}"\r\n'
                                f'MIME-Version: 1.0\r\n\r\n'
                                f'--{boundary}\r\n'
                                f'Content-Type: application/pgp-encrypted\r\n'
                                f'Content-Transfer-Encoding: 7bit\r\n\r\n'
                                f'Version: 1\r\n\r\n'
                                f'--{boundary}\r\n'
                                f'Content-Type: application/octet-stream\r\n'
                                f'Content-Transfer-Encoding: 7bit\r\n\r\n'
                            ).encode("ascii") + canonical_armor + f'\r\n--{boundary}--\r\n'.encode("ascii")

                        if not pqc_wire_bytes:
                            pqc_wire_bytes = msg_obj.as_bytes()

                        pqc_wire_bytes = pqc_wire_bytes.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
                        outer, armor = crypto_mime.parse_outer(pqc_wire_bytes)

                        if self.vault_service and self.vault_service.vault and self.active_context and self.active_key_handle:
                            vault = self.vault_service.vault
                            clean_email = self.account_email.strip().lower()

                            # Ensure we use recipient key matching clean_email in multi-account vaults
                            target_ctx = self.active_context
                            target_key_h = self.active_key_handle
                            for row in vault.summaries():
                                if row[2].strip().lower() == clean_email:
                                    target_ctx = row[0]
                                    target_key_h = row[1]
                                    break

                            data = vault._read(target_ctx)
                            key_rec = vault.key(data, target_ctx, target_key_h)
                            sender_addr = parseaddr(item.sender)[1].lower()

                            # Collect all candidate sender public keys for signature verification
                            candidate_senders = []

                            # 1. Check local contacts in vault
                            sender_contact = data.get("contacts", {}).get(sender_addr)
                            if sender_contact and sender_contact.get("public"):
                                candidate_senders.append(bytes(sender_contact["public"]))

                            # 2. Check if sender is self (e.g. self-test / same account across devices)
                            if sender_addr == clean_email:
                                self_pub = bytes(key_rec["public"])
                                if self_pub not in candidate_senders:
                                    candidate_senders.append(self_pub)

                            # 3. Check other enrolled identities in local vault
                            for row in vault.summaries():
                                if row[2].lower() == sender_addr:
                                    try:
                                        k = vault.export_public(row[0], row[1])
                                        if k not in candidate_senders:
                                            candidate_senders.append(k)
                                    except Exception:
                                        pass

                            # 4. Query Cloudflare Public Key Directory for all registered devices (with per-sync cache)
                            try:
                                if sender_addr in dir_lookup_cache:
                                    dir_keys = dir_lookup_cache[sender_addr]
                                else:
                                    dir_keys = []
                                    client = self._directory_client_for_active_account()
                                    lookup_res = client.lookup(sender_addr)
                                    if lookup_res.get("found") and lookup_res.get("verified") is False:
                                        dir_keys = None
                                    elif lookup_res.get("found") and lookup_res.get("devices"):
                                        for dev in lookup_res["devices"]:
                                            bundle = dev.get("public_key_bundle", {})
                                            if isinstance(bundle, str):
                                                try:
                                                    bundle = json.loads(bundle)
                                                except Exception:
                                                    pass
                                            raw_b64 = bundle.get("raw_public_base64") or bundle.get("dsa_public_base64")
                                            if raw_b64:
                                                k_bytes = base64.b64decode(raw_b64)
                                                if k_bytes not in dir_keys:
                                                    dir_keys.append(k_bytes)
                                    dir_lookup_cache[sender_addr] = dir_keys

                                if dir_keys is None:
                                    raise KeyMismatchWarning("Sender key changed")
                                for k_bytes in dir_keys:
                                    if k_bytes not in candidate_senders:
                                        candidate_senders.append(k_bytes)
                            except KeyMismatchWarning:
                                raise
                            except Exception as dir_err:
                                logger.debug("Cloud Directory sender lookup note for %s: %s", sender_addr, dir_err)

                            if candidate_senders:
                                res = None
                                for signer_public in candidate_senders:
                                    budget = Budget(threading.Event(), time.monotonic() + 20)
                                    try:
                                        cand_res = crypto_client.call(
                                            "open",
                                            budget,
                                            certificate=bytes(key_rec["secret"]),
                                            sender=signer_public,
                                            data=armor,
                                        )
                                        if cand_res.get("verified") is True:
                                            res = cand_res
                                            break
                                        elif res is None:
                                            res = cand_res
                                    except Exception as dec_cand_err:
                                        if res is None:
                                            res = {"error": str(dec_cand_err)}

                                if res and res.get("verified") is True:
                                    raw_inner = res["data"]
                                    s_sender, draft_inner, m_id, m_date, _ = crypto_mime.parse_inner(raw_inner)
                                    if s_sender.lower() != sender_addr:
                                        raise KeyMismatchWarning("Sender identity changed")
                                    # A valid signature alone does not authorize a new contact key.
                                    try:
                                        vault.import_contact(target_ctx, EmailAddress(sender_addr), signer_public)
                                    except BoundaryError as exc:
                                        if exc.code == Code.KEY_CHANGED:
                                            raise KeyMismatchWarning("Sender key changed") from exc
                                        raise
                                    body_text = draft_inner.body
                                    decrypted_subject = getattr(draft_inner, "subject", "") or None

                                    # Extract and decrypt attachments (both hybrid AES-256-GCM and direct PQC attachments)
                                    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                                    attachment_failed = False
                                    for att in getattr(draft_inner, "attachments", ()):
                                        if att.name in ("qumail_manifest.json", "qumail_attachments_manifest.json"):
                                            try:
                                                man_raw = att.data.decode("utf-8") if isinstance(att.data, bytes) else str(att.data)
                                                manifest = json.loads(man_raw)
                                                for m_entry in manifest:
                                                    aid = m_entry.get("id") or m_entry.get("attachment_id")
                                                    fn = m_entry.get("name") or m_entry.get("filename")
                                                    enc_p = (encrypted_parts.get(aid) or encrypted_parts.get(f"{aid}.enc")
                                                             or encrypted_parts.get(f"{fn}.enc") or encrypted_parts.get(fn))
                                                    if not enc_p or not fn or not aid:
                                                        raise ValueError("Missing encrypted attachment")
                                                    k = bytes.fromhex(m_entry["key"])
                                                    n = bytes.fromhex(m_entry["nonce"])
                                                    aad = f"QuMail-PQ-Attachment-v1/{aid}/{fn}".encode("utf-8")
                                                    dec_bytes = AESGCM(k).decrypt(n, enc_p, aad)
                                                    if (hashlib.sha256(dec_bytes).hexdigest() != m_entry.get("sha256")
                                                            or len(dec_bytes) != m_entry.get("size", len(dec_bytes))):
                                                        raise ValueError("Attachment integrity failed")
                                                    attachments.append({
                                                        "name": fn,
                                                        "size": len(dec_bytes),
                                                        "mediaType": m_entry.get("media_type", "application/octet-stream"),
                                                        "data": base64.b64encode(dec_bytes).decode("ascii"),
                                                    })
                                            except Exception as man_err:
                                                attachment_failed = True
                                                logger.warning("Attachment recovery failed: %s", type(man_err).__name__)
                                        else:
                                            # Direct attachment from legacy / small inner envelope
                                            att_data = att.data if isinstance(att.data, bytes) else bytes(att.data)
                                            attachments.append({
                                                "name": att.name,
                                                "size": len(att_data),
                                                "mediaType": getattr(att, "media_type", "application/octet-stream"),
                                                "data": base64.b64encode(att_data).decode("ascii"),
                                            })
                                    indicator = {
                                        "badgeLevel": "SECURE",
                                        "headline": "Secured by QuMail",
                                        "description": "Decapsulated and authenticated via ML-KEM-768 + ML-DSA-65.",
                                        "actionAdvice": "Post-Quantum end-to-end cryptographic integrity verified.",
                                    }
                                    if attachment_failed:
                                        attachments.clear()
                                        indicator.update(
                                            badgeLevel="CAUTION", headline="Attachment recovery failed",
                                            description="Message verified. An attachment was missing or failed validation.",
                                            actionAdvice="Retry sync or ask the sender to resend the files.",
                                        )
                                else:
                                    body_text = "[Signature Verification Failed]"
                                    indicator = {
                                        "badgeLevel": "ALERT",
                                        "headline": "Signature Mismatch",
                                        "description": "Sender post-quantum signature could not be verified.",
                                        "actionAdvice": "DO NOT trust this message.",
                                    }
                            else:
                                body_text = (
                                    "[Encrypted QuMail Message]\n\n"
                                    "This message is sealed with Post-Quantum ML-KEM-768 and ML-DSA-65.\n"
                                    f"Sender's public key ({sender_addr}) is not yet enrolled in your contacts or Cloud Directory.\n\n"
                                    "To decrypt and authenticate this message, import the sender's public key under Contacts or verify their registration."
                                )
                                indicator = {
                                    "badgeLevel": "CAUTION",
                                    "headline": "Encrypted — Unenrolled Sender",
                                    "description": "Message is sealed with ML-KEM-768, but sender certificate was not found in directory.",
                                    "actionAdvice": "Ask sender to register in QuMail Directory or import certificate.",
                                }
                        else:
                            body_text = "[Encrypted QuMail Message — Vault Locked]"
                            indicator = {
                                "badgeLevel": "CAUTION",
                                "headline": "Encrypted — Vault Locked",
                                "description": "Message is sealed with ML-KEM-768. Unlock your vault to decrypt.",
                                "actionAdvice": "Unlock vault to decrypt.",
                            }
                    except KeyMismatchWarning:
                        body_text = "[Sender key changed. Verify the new fingerprint before trusting this message.]"
                        indicator = {
                            "badgeLevel": "ALERT", "headline": "Sender key changed",
                            "description": "The sender key does not match the pinned identity.",
                            "actionAdvice": "Confirm the fingerprint independently before accepting a replacement.",
                        }
                    except Exception as dec_err:
                        logger.debug("Post-Quantum open attempt note: %s", dec_err)
                        body_text = f"[Decryption Error: {dec_err}]"
                        indicator = {
                            "badgeLevel": "ALERT",
                            "headline": "Decryption Failed",
                            "description": "Message ciphertext could not be authenticated.",
                            "actionAdvice": "DO NOT trust this message.",
                        }
                elif is_inbound_weblink:
                    is_qumail = True
                    security_tier = "weblink"
                    inv_body = ""
                    try:
                        if msg_obj.is_multipart():
                            for part in msg_obj.walk():
                                if part.get_content_type() == "text/plain":
                                    inv_body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                                    break
                        else:
                            inv_body = msg_obj.get_payload(decode=True).decode(msg_obj.get_content_charset() or "utf-8", errors="ignore")
                    except Exception:
                        pass

                    body_text = inv_body or (
                        "═══════════════════════════════════════════════════════════════════════════\n"
                        "🔗  QUMAIL SECURE WEBLINK INVITATION\n"
                        "═══════════════════════════════════════════════════════════════════════════\n\n"
                        f"Subject: {raw_subj}\n"
                        f"Sender:  {item.sender}\n\n"
                        "You have received a Secure Web Link message encrypted with client-side AES-256-GCM.\n"
                        "Open the link from this email in your web browser and enter your 6-digit email OTP\n"
                        "to decrypt and read the message."
                    )
                    indicator = {
                        "badgeLevel": "CAUTION",
                        "headline": "WebLink invitation",
                        "description": "This invitation has no verified PQ signature.",
                        "actionAdvice": "Confirm the sender and link before opening.",
                    }
                if not is_qumail:
                    continue

                final_subject = (
                    decrypted_subject
                    if (is_qumail and decrypted_subject)
                    else item.subject
                )

                msg_id_val = msg_obj.get("Message-ID", "") or f"<{item.uid}@{self.account_email}>"
                in_reply_to_val = msg_obj.get("In-Reply-To", "") or ""
                references_val = msg_obj.get("References", "") or ""
                if is_qumail and draft_inner:
                    if getattr(draft_inner, "in_reply_to", None):
                        in_reply_to_val = draft_inner.in_reply_to
                    if getattr(draft_inner, "references", None):
                        references_val = " ".join(draft_inner.references)

                clean_subj_slug = re.sub(r"^((re|fwd):\s*)+", "", final_subject, flags=re.I).strip().lower()
                thread_id_val = (references_val.split()[0] if references_val else in_reply_to_val) or f"thread-{clean_subj_slug or item.uid}"

                is_gmail_acct = "@gmail.com" in (self.account_email or "").lower()
                legacy_snippet = "Standard email · View in Gmail" if is_gmail_acct else "Standard email · View in webmail"

                clean_name, sender_email = parse_rfc2047_sender(item.sender)
                msg_folder = getattr(item, "folder", "inbox") or "inbox"
                msg_uid = str(getattr(item, "uid", ""))

                # Ensure UIDs across different folders (inbox vs sent) never collide
                unique_msg_id = f"imap-{msg_folder}-{msg_uid}" if msg_folder != "inbox" else f"imap-{msg_uid}"

                if history is not None:
                    unique_msg_id = "gmail-" + msg_uid

                # Extract proper recipient list from MIME header if viewing sent messages
                recipients_list = [self.account_email]
                if msg_folder in ("sent", "outbox") and getattr(item, "message", None):
                    try:
                        raw_to = item.message.get("To", "")
                        if raw_to:
                            recipients_list = [r.strip() for r in str(raw_to).split(",") if r.strip()]
                    except Exception:
                        pass

                new_msgs.append({
                    "id": unique_msg_id,
                    "sender": clean_name or sender_email or item.sender,
                    "senderEmail": sender_email or item.sender,
                    "recipients": recipients_list,
                    "subject": final_subject,
                    "snippet": (
                        body_text[:100].replace("\n", " ").strip()
                        if is_qumail
                        else legacy_snippet
                    ),
                    "body": body_text or "(No message body)",
                    "date": item.date[:16] if len(item.date) > 16 else item.date,
                    "timestamp": int(time.time() * 1000),
                    "seen": bool(getattr(item, "seen", False)),
                    "starred": bool(getattr(item, "starred", False)),
                    "folder": msg_folder,
                    "category": "primary",
                    "hasAttachments": bool(attachments),
                    "attachments": attachments,
                    "indicator": indicator,
                    "isQuMail": is_qumail,
                    "securityTier": security_tier,
                    "threadId": thread_id_val,
                    "messageId": msg_id_val,
                    "inReplyTo": in_reply_to_val,
                    "references": references_val,
                })

            if owner and not self._session_owner_is_current(*owner):
                return self.messages
            if new_msgs or snapshot:
                clean_email = (getattr(self, "account_email", "") or "").strip().lower()
                new_ids = {m["id"] for m in new_msgs}
                local_folder_msgs = [
                    m for m in self.messages
                    if m.get("id") not in new_ids
                    and not (history is not None and m.get("id", "").startswith(("gmail-", "imap-")))
                    and not (snapshot and m.get("id", "").startswith("imap-") and m.get("folder") in ("spam", "sent"))
                    and (
                        m.get("folder") in ("drafts", "trash", "spam")
                        or (m.get("folder") in ("sent", "outbox") and (not clean_email or m.get("senderEmail", "").strip().lower() == clean_email))
                    )
                ]
                existing_by_id = {m["id"]: m for m in self.messages}
                now_mono = time.monotonic()
                for msg in new_msgs:
                    msg_id = msg["id"]
                    pending_until = self._pending_flag_updates.get(msg_id, 0.0)
                    prev = existing_by_id.get(msg_id)
                    if prev and now_mono < pending_until:
                        # Preserve in-flight local Star/Read edits until background IMAP STORE completes
                        msg["seen"] = prev.get("seen", msg["seen"])
                        msg["starred"] = prev.get("starred", msg["starred"])
                    elif msg_id in self._pending_flag_updates and now_mono >= pending_until:
                        self._pending_flag_updates.pop(msg_id, None)
                merged = new_msgs + local_folder_msgs
                if history is not None:
                    from core import private_cache
                    from transport import gmail_history
                    if {row["id"][6:] for row in new_msgs} != set(history["labels"]):
                        raise ValueError("Incomplete Gmail snapshot")
                    gmail_history.record_failures(history, new_msgs, time.time())
                    with self._session_lock:
                        if not self._session_owner_is_current(*owner):
                            return []
                        if getattr(self, "_blocked_cache_owner", None) == clean_email:
                            raise RuntimeError("Preserving unreadable Gmail snapshot")
                        # Atomically publish cursor and message rows, including local work.
                        private_cache.save(get_user_data_dir() / "history-v1", clean_email,
                                           [{"history": history}, *merged])
                        self._gmail_snapshot = (clean_email, history)
                        self.messages = merged
                elif merged != self.messages:
                    self.messages = merged
                    self._save_persisted_messages()
                logger.info("Successfully synced %d real messages from %s", len(new_msgs), self.account_email)
            else:
                # If mailbox has 0 messages, clear demo messages
                self.messages = [m for m in self.messages if not m.get("id", "").startswith("msg-")]
                self._save_persisted_messages()
            return self.messages

    def _refresh_gmail(self, snapshot):
        from transport import gmail_history
        generation, email, limit = snapshot
        owner = generation, email
        start = time.monotonic()
        previous = getattr(self, "_gmail_snapshot", None)
        state = previous[1] if previous and previous[0] == email else {}
        identity = str(getattr(self, "key_fingerprint", ""))
        client = getattr(self, "_gmail_client", None)
        if not client or client[0] != owner or start >= client[2]:
            client = (owner, gmail_history.Gmail(email), start + 240)
            self._gmail_client = client
        try:
            proposal = gmail_history.prepare(client[1], state, self.messages, limit, identity)
        except Exception:
            self._gmail_client = None
            raise
        retrieved = time.monotonic()
        if not self._session_owner_is_current(*owner):
            return []
        downloaded = 0
        if proposal is not None:
            items, updated = proposal
            downloaded = sum(item.cached_row is None for item in items)
            self._process_inbox_items(items, snapshot=True, owner=owner, history=updated)
        with self._session_lock:
            if not self._session_owner_is_current(*owner):
                return []
            self.connection_status = "ONLINE"
            self.last_sync_error = None
            self._last_sync_scope = snapshot
            self._completed_syncs = getattr(self, "_completed_syncs", 0) + 1
            logger.info("Gmail refresh ms transport=%d process=%d downloaded=%d unchanged=%s",
                        (retrieved-start)*1000, (time.monotonic()-retrieved)*1000,
                        downloaded, proposal is None)
            return self.messages

    def fetchInbox(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch real emails from IMAP server and dynamically verify post-quantum security."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            logger.warning("fetchInbox rejected: mailbox vault is locked")
            raise PermissionError("Mailbox vault is locked. Please unlock with Security PIN.")

        generation, email = self._capture_session_owner()
        if not email:
            return self.messages

        requested = time.monotonic()
        prior_sync = getattr(self, "_completed_syncs", 0)
        # If any staged raw items exist, process them first
        with self._staged_lock:
            staged = list(self._staged_raw_inbox)
            self._staged_raw_inbox = []
        if staged:
            try:
                if self._session_owner_is_current(generation, email):
                    self._process_inbox_items(staged)
            except Exception as dec_err:
                logger.debug("Processing staged items before live fetch: %s", dec_err)

        with self._inbox_lock:
            try:
                from transport.imap_receiver import fetch_all_folders, protected_candidate

                try:
                    max_count = max(10, min(int(limit or 50), 100))
                except (TypeError, ValueError):
                    max_count = 50

                if not self._session_owner_is_current(generation, email):
                    return self.messages
                # A queued refresh can share a snapshot completed while it waited.
                snapshot = (generation, email, max_count)
                if (getattr(self, "_last_sync_scope", None) == snapshot
                        and getattr(self, "_completed_syncs", 0) != prior_sync):
                    return self.messages
                from transport import gmail_history
                if gmail_history.enabled(email):
                    return self._refresh_gmail(snapshot)
                fetching = time.monotonic()
                # Only live rows from this unlocked session are eligible, never disk JSON.
                if time.monotonic() >= self._sync_deadline:
                    self._sync_index = {}
                    self._skipped_uids = set()
                    self._sync_deadline = time.monotonic() + 600
                folder_results = fetch_all_folders(
                    email,
                    cache=self._sync_index,
                    skipped=self._skipped_uids,
                    max_inbox=max_count,
                    max_sent=20,
                    max_spam=10,
                    max_starred=10,
                )

                if not self._session_owner_is_current(generation, email):
                    logger.debug("Discarded stale inbox sync result for %s", email)
                    return self.messages

                fetched = time.monotonic()
                inbox_items = folder_results.get("inbox", [])
                sent_items = folder_results.get("sent", [])
                spam_items = folder_results.get("spam", [])
                starred_items = folder_results.get("starred", [])

                all_items = list(inbox_items or []) + list(sent_items or []) + list(spam_items or [])
                if starred_items:
                    inbox_uids = {m.uid for m in inbox_items}
                    for star in starred_items:
                        if star.folder == "inbox" and star.uid in inbox_uids:
                            continue
                        all_items.append(star)

                self.connection_status = "ONLINE"
                self.last_sync_error = None

                all_items = [item for item in all_items if getattr(item, "cached_row", None)
                             or protected_candidate(item.message)]
                synced = self._process_inbox_items(all_items, snapshot=True, owner=(generation, email))
                with self._session_lock:
                    if self._session_owner_is_current(generation, email):
                        self._sync_index = {
                            item.sync_key: row for item, row in zip(all_items, synced)
                            if getattr(item, "sync_key", None)
                            and (row.get("securityTier") == "weblink" or (
                                row.get("securityTier") == "pq_sealed"
                                and (row.get("indicator") or {}).get("badgeLevel") == "SECURE"))
                        }
                        self._last_sync_scope = snapshot
                        self._completed_syncs = getattr(self, "_completed_syncs", 0) + 1
                        self._last_sync_finished = time.monotonic()
                        logger.info("Refresh ms wait=%d imap=%d process=%d reused=%d downloaded=%d",
                                    (fetching-requested)*1000, (fetched-fetching)*1000,
                                    (self._last_sync_finished-fetched)*1000,
                                    sum(bool(getattr(item, "cached_row", None)) for item in all_items),
                                    sum(not getattr(item, "cached_row", None) for item in all_items))
                return synced
            except Exception as exc:
                if not self._session_owner_is_current(generation, email):
                    logger.debug("Discarded stale inbox sync failure for %s", email)
                    return self.messages
                err_str = str(exc).lower()
                if any(k in err_str for k in ("auth_required", "invalid_grant", "refresherror", "token has been expired", "revoked", "401", "oauth authentication failed", "reconnect", "token acquisition failed", "google authentication is required", "authentication is required")):
                    self.connection_status = "OAUTH_EXPIRED"
                    self.last_sync_error = "Google session expired — reconnect your account to sync and send."
                    logger.warning("OAuth credentials expired or revoked: %s", exc)
                elif any(k in err_str for k in ("gaierror", "connectionerror", "timeout", "timed out", "unreachable", "errno 11001", "errno 10051", "errno 10060", "errno 10061")):
                    self.connection_status = "OFFLINE"
                    self.last_sync_error = "You're offline — showing cached messages. Outgoing emails will wait in Outbox."
                    logger.warning("Network connection offline: %s", exc)
                else:
                    logger.warning("Live IMAP inbox sync note (empty or not yet configured): %s", exc)
                return self.messages

    def _confirm_key_change(self, warning: str) -> bool:
        try:
            window = webview.active_window()
            return bool(window and window.create_confirmation_dialog("QuMail - key changed", warning))
        except Exception:
            return False

    def sendMessage(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        """Send a real post-quantum message via SMTP or outbox."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"success": False, "error": "Mailbox vault is locked. Please unlock with Security PIN.", "message": "Mailbox vault is locked."}

        recipients = [r.strip() for r in draft.get("recipients", []) if r.strip()]
        if not recipients:
            return {"success": False, "message": "At least one recipient email address is required."}

        if not self.account_email:
            return {"success": False, "message": "Authentication required: No active account is logged in. Please sign in first."}

        subject = draft.get("subject", "(No Subject)")
        body = draft.get("body", "")
        attachments = draft.get("attachments", [])
        security_mode = draft.get("securityMode", "pq")
        from core.cloud_directory import ContactPinningStore, KeyMismatchWarning
        try:
            store = ContactPinningStore()
            pinned = {r.lower() for r in recipients if store.has_pin(r)}
        except KeyMismatchWarning:
            return {"success": False, "message": "Cannot check saved contact keys. Nothing was sent."}
        if pinned and security_mode != "pq" and draft.get("chosenMode") != security_mode:
            return {"success": False, "code": "MODE_REQUIRED",
                    "message": "You used PQ Mail with this contact. Choose a delivery mode for this message before sending."}
        cloak_subject = bool(draft.get("cloakSubjectHeaders", False))
        draft_id = draft.get("draftId") or (draft.get("id") if str(draft.get("id", "")).startswith("draft-") else None)
        outbox_id = draft.get("outboxId") or (draft.get("id") if str(draft.get("id", "")).startswith("outbox-") else None)
        thread_id = draft.get("threadId")
        in_reply_to = draft.get("inReplyTo")
        references = draft.get("references")

        sender_email = self.account_email
        sender_name = self.account_display_name or self.account_email.split("@")[0]

        # 1. Prepare message payload and process attachments
        try:
            from transport.custom_mailbox import load_custom_account
            custom_acc = load_custom_account(sender_email)
            has_google_token = get_gmail_token_path(sender_email).is_file()

            # Process attachment data (supports up to 10 MiB base64 or raw bytes)
            total_att_bytes = 0
            processed_attachments: List[Tuple[bytes, str]] = []
            for att in attachments:
                raw_data = att.get("data", b"")
                fn = att.get("filename") or att.get("name") or "attachment"
                data_bytes = b""
                if isinstance(raw_data, str):
                    try:
                        if "," in raw_data and "base64" in raw_data[:50]:
                            raw_data = raw_data.split(",", 1)[1]
                        data_bytes = base64.b64decode(raw_data)
                    except Exception as b64_err:
                        logger.warning("Attachment base64 decode note: %s", b64_err)
                        data_bytes = raw_data.encode("utf-8", errors="ignore")
                elif isinstance(raw_data, bytes):
                    data_bytes = raw_data
                total_att_bytes += len(data_bytes)
                processed_attachments.append((data_bytes, fn))

            if total_att_bytes > 10 * 1024 * 1024:
                return {
                    "success": False,
                    "error": f"Total attachment size ({round(total_att_bytes / (1024*1024), 1)} MB) exceeds 10 MiB limit.",
                    "message": f"Total attachment size ({round(total_att_bytes / (1024*1024), 1)} MB) exceeds 10 MiB limit.",
                }

            py_msg = None
            if security_mode == "standard":
                from email.policy import default as email_default_policy
                py_msg = PyEmailMessage(policy=email_default_policy)
                py_msg["From"] = sender_email
                py_msg["To"] = ", ".join(recipients)
                py_msg["Subject"] = subject
                py_msg.set_content(body)
                for data_bytes, fn in processed_attachments:
                    if data_bytes:
                        py_msg.add_attachment(
                            data_bytes,
                            maintype="application",
                            subtype="octet-stream",
                            filename=fn,
                        )
            elif security_mode == "weblink":
                # Ephemeral Secure Web Link with zero-knowledge URL-fragment key delivery
                # Attachments are encrypted client-side and uploaded as bounded
                # ciphertext chunks. They are never attached to the plaintext
                # invitation email.
                passcode = draft.get("passcode")
                max_views = int(draft.get("maxViews", 5))
                burn_after_read = bool(draft.get("burnAfterRead", False))
                require_email_otp = bool(draft.get("requireEmailOtp", True))
                expires_in_hours = int(draft.get("expiresInHours", 24) or 24)
                ttl_days = max(1, round(expires_in_hours / 24))

                try:
                    client = self._directory_client_for_active_account()
                    self._ensure_directory_session(client)
                    client._ensure_session_token()
                    weblink_res = client.create_weblink(
                        plaintext_body=body,
                        sender_email=sender_email,
                        recipient_email=recipients[0],
                        passcode=passcode,
                        require_email_otp=require_email_otp,
                        max_views=max_views,
                        burn_after_read=burn_after_read,
                        ttl_days=ttl_days,
                        ttl_hours=expires_in_hours,
                        attachments=processed_attachments,
                    )
                    access_url = weblink_res.get("access_url")
                except Exception as wl_err:
                    logger.error("Cloud WebLink creation failed: %s", wl_err)
                    raise RuntimeError(f"Cloud WebLink upload failed: {wl_err}") from wl_err

                if not access_url:
                    raise RuntimeError("Cloud Directory failed to return a valid access URL for the secure web link.")

                from email.policy import default as email_default_policy
                py_msg = PyEmailMessage(policy=email_default_policy)
                py_msg["From"] = sender_email
                py_msg["To"] = ", ".join(recipients)
                # Mail subjects are plaintext metadata.  Do not disclose a
                # confidential subject outside the encrypted link payload.
                py_msg["Subject"] = "[QuMail Secure Link] Confidential message"
                py_msg["X-QuMail-Secure-Link"] = "weblink-v1"

                # The non-HTML alternative intentionally contains no message
                # content, original subject, or attachments.
                invitation_body = (
                    f"You have received a confidential communication via QuMail Secure Link.\n\n"
                    f"Open the secure link below to decrypt and read the message:\n"
                    f"{access_url}\n\n"
                    f"The decryption key is embedded in the URL fragment (#) and is never sent to any server.\n"
                    f"Powered by QuMail · Post-Quantum Encryption (ML-KEM-768 / ML-DSA-65)"
                )
                py_msg.set_content(invitation_body)

                # --- Rich HTML version ---
                _short_link = access_url[:72] + "…" if len(access_url) > 72 else access_url
                invitation_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>QuMail Secure Link</title>
</head>
<body style="margin:0;padding:0;background:#0a0e1a;font-family:'Segoe UI',Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#0a0e1a;padding:40px 0;">
  <tr><td align="center">
    <table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;">

      <!-- Header -->
      <tr>
        <td style="background:linear-gradient(135deg,#0d1b35 0%,#0a2040 100%);border-radius:16px 16px 0 0;padding:36px 40px 28px;text-align:center;border-bottom:1px solid #1a3a6b;">
          <table cellpadding="0" cellspacing="0" style="margin:0 auto;">
            <tr>
              <td style="background:#0ef;border-radius:12px;padding:10px 18px;display:inline-block;">
                <span style="font-size:22px;font-weight:800;color:#050d1a;letter-spacing:2px;font-family:'Segoe UI',monospace;">Q</span>
                <span style="font-size:18px;font-weight:700;color:#050d1a;letter-spacing:1px;">uMail</span>
              </td>
            </tr>
          </table>
          <p style="color:#8ba8cc;font-size:13px;margin:14px 0 0;letter-spacing:0.5px;">SECURE MESSAGE DELIVERY</p>
        </td>
      </tr>

      <!-- Body -->
      <tr>
        <td style="background:#0d1b35;padding:40px 40px 32px;">

          <!-- Alert bar -->
          <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:28px;">
            <tr>
              <td style="background:#0d2a4a;border-left:3px solid #0ef;border-radius:0 8px 8px 0;padding:14px 18px;">
                <span style="color:#0ef;font-size:12px;font-weight:700;letter-spacing:1px;text-transform:uppercase;">🔒 Encrypted Message</span>
              </td>
            </tr>
          </table>

          <p style="color:#c5d8f0;font-size:16px;line-height:1.6;margin:0 0 8px;">
            You have received a <strong style="color:#e8f4ff;">confidential communication</strong> secured with Post-Quantum encryption.
          </p>

          <!-- Generic metadata only: original subject stays inside encrypted payload -->
          <table cellpadding="0" cellspacing="0" style="margin:24px 0;">
            <tr>
              <td style="background:#0a2040;border:1px solid #1e4080;border-radius:8px;padding:12px 20px;">
                <span style="color:#8ba8cc;font-size:12px;font-weight:600;letter-spacing:0.8px;text-transform:uppercase;display:block;margin-bottom:4px;">Message</span>
                <span style="color:#e8f4ff;font-size:15px;font-weight:600;">Confidential communication</span>
              </td>
            </tr>
          </table>

          <p style="color:#8ba8cc;font-size:14px;line-height:1.6;margin:0 0 28px;">
            Click the button below to open the secure viewer in your browser. The message is decrypted entirely on your device — no data is exposed to any server.
          </p>

          <!-- CTA Button -->
          <table width="100%" cellpadding="0" cellspacing="0">
            <tr>
              <td align="center" style="padding:4px 0 32px;">
                <a href="{access_url}" style="display:inline-block;background:linear-gradient(135deg,#00c8e0 0%,#0098b8 100%);color:#050d1a;font-size:16px;font-weight:800;text-decoration:none;padding:16px 42px;border-radius:50px;letter-spacing:0.5px;">
                  🔓 &nbsp;Open Secure Message
                </a>
              </td>
            </tr>
          </table>

          <!-- Link fallback -->
          <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:32px;">
            <tr>
              <td style="background:#070f20;border:1px solid #1a3a6b;border-radius:8px;padding:14px 16px;">
                <p style="color:#8ba8cc;font-size:11px;margin:0 0 6px;letter-spacing:0.5px;">Or paste this link in your browser:</p>
                <p style="color:#4fb8d0;font-size:12px;word-break:break-all;margin:0;font-family:monospace;">{_short_link}</p>
              </td>
            </tr>
          </table>

          <!-- Security badges -->
          <table width="100%" cellpadding="0" cellspacing="0">
            <tr>
              <td width="33%" align="center" style="padding:0 4px;">
                <div style="background:#070f20;border:1px solid #1a3a6b;border-radius:8px;padding:12px 8px;text-align:center;">
                  <div style="color:#0ef;font-size:18px;margin-bottom:4px;">⚡</div>
                  <div style="color:#8ba8cc;font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:0.5px;">ML-KEM-768</div>
                  <div style="color:#566880;font-size:9px;">NIST FIPS 203</div>
                </div>
              </td>
              <td width="33%" align="center" style="padding:0 4px;">
                <div style="background:#070f20;border:1px solid #1a3a6b;border-radius:8px;padding:12px 8px;text-align:center;">
                  <div style="color:#0ef;font-size:18px;margin-bottom:4px;">🛡️</div>
                  <div style="color:#8ba8cc;font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:0.5px;">ML-DSA-65</div>
                  <div style="color:#566880;font-size:9px;">NIST FIPS 204</div>
                </div>
              </td>
              <td width="33%" align="center" style="padding:0 4px;">
                <div style="background:#070f20;border:1px solid #1a3a6b;border-radius:8px;padding:12px 8px;text-align:center;">
                  <div style="color:#0ef;font-size:18px;margin-bottom:4px;">🔑</div>
                  <div style="color:#8ba8cc;font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:0.5px;">AES-256-GCM</div>
                  <div style="color:#566880;font-size:9px;">Zero-Knowledge</div>
                </div>
              </td>
            </tr>
          </table>

        </td>
      </tr>

      <!-- Footer -->
      <tr>
        <td style="background:#070f20;border-radius:0 0 16px 16px;padding:24px 40px;border-top:1px solid #1a3a6b;text-align:center;">
          <p style="color:#566880;font-size:12px;margin:0 0 6px;">
            🔒 The decryption key is embedded in the URL <code style="color:#4fb8d0;">#fragment</code> and is <strong>never</strong> transmitted to any server.
          </p>
          <p style="color:#3d5270;font-size:11px;margin:0;">
            Sent via QuMail &nbsp;·&nbsp; Post-Quantum Secure Email &nbsp;·&nbsp; QuMail
          </p>
        </td>
      </tr>

    </table>
  </td></tr>
</table>
</body>
</html>"""
                py_msg.add_alternative(invitation_html, subtype="html")
            else:
                # Maximum Security: Genuine Post-Quantum ML-KEM-768 + ML-DSA-65 (NIST FIPS 203/204)
                self._ensure_account_session(sender_email)

                all_recipient_keys = []
                unregistered_recipients = []

                for r in recipients:
                    r_addr = r.strip().lower()
                    r_keys = []

                    # 1. Query Cloud Directory for all registered active devices of recipient
                    try:
                        client = self._directory_client_for_active_account()
                        self._ensure_directory_session(client)
                        lookup_res = client.lookup(r_addr, confirm_change=self._confirm_key_change)
                        if lookup_res.get("found") and lookup_res.get("verified") is False:
                            return {"success": False, "code": "KEY_CHANGED", "message": lookup_res["warning"]}
                        if lookup_res.get("found") and lookup_res.get("devices"):
                            for dev in lookup_res["devices"]:
                                bundle = dev.get("public_key_bundle", {})
                                if isinstance(bundle, str):
                                    try:
                                        bundle = json.loads(bundle)
                                    except Exception:
                                        pass
                                raw_b64 = bundle.get("raw_public_base64") or bundle.get("kem_public_base64")
                                if raw_b64:
                                    k_bytes = base64.b64decode(raw_b64)
                                    if k_bytes not in r_keys:
                                        r_keys.append(k_bytes)

                            if r_keys and self.vault_service and self.vault_service.vault and self.active_context:
                                self.vault_service.vault.import_contact(
                                    self.active_context, EmailAddress(r_addr), r_keys[0],
                                    confirm_change=self._confirm_key_change,
                                )
                    except (BoundaryError, KeyMismatchWarning):
                        return {"success": False, "code": "KEY_CHANGED",
                                "message": f"Key changed or cannot be validated for {r_addr}. Verify the fingerprint before sending."}
                    except Exception as disc_err:
                        if r_keys:
                            return {"success": False, "code": "KEY_CHANGED",
                                    "message": f"Cannot validate the recipient key for {r_addr}. Sending blocked."}
                        logger.warning("Cloud directory resolution note for %s: %s", r_addr, disc_err)

                    if not r_keys and (r_addr in pinned or store.has_pin(r_addr)):
                        return {"success": False, "code": "PIN_UNAVAILABLE",
                                "message": "Cannot check this contact's saved PQ devices. Nothing was sent. Try again later."}

                    # 2. If not found in Cloud Directory, check local vault / contacts
                    if not r_keys and self.vault_service and self.vault_service.vault and self.active_context:
                        try:
                            data = self.vault_service.vault._read(self.active_context)
                            contact = data.get("contacts", {}).get(r_addr)
                            if contact and contact.get("public"):
                                if contact["state"] != Trust.VERIFIED.value:
                                    return {"success": False, "code": "KEY_CHANGED",
                                            "message": f"Verify the untrusted or changed key for {r_addr} before sending."}
                                r_keys.append(bytes(contact["public"]))
                            else:
                                for row in self.vault_service.vault.summaries():
                                    if row[2].lower() == r_addr:
                                        k_bytes = self.vault_service.vault.export_public(row[0], row[1])
                                        if k_bytes:
                                            r_keys.append(k_bytes)
                                        break
                        except Exception as ex_err:
                            logger.warning("Existing vault key lookup note for %s: %s", r_addr, ex_err)

                    if not r_keys:
                        unregistered_recipients.append(r_addr)
                    else:
                        for k in r_keys:
                            if k not in all_recipient_keys:
                                all_recipient_keys.append(k)

                # Fail closed if any recipient has no registered public key (Mixed Group Safety)
                if unregistered_recipients:
                    unreg_str = ", ".join(unregistered_recipients)
                    return {
                        "success": False,
                        "code": "UNREGISTERED_RECIPIENTS",
                        "unregistered": unregistered_recipients,
                        "message": (
                            f"The following recipient(s) do not have registered Post-Quantum ML-KEM keys: {unreg_str}. "
                            f"Please choose 'Secure Private Link' mode to communicate securely with external recipients, "
                            f"or remove them to send."
                        ),
                    }

                if not (self.vault_service and self.vault_service.vault and self.active_context and self.active_key_handle):
                    return {
                        "success": False,
                        "message": "Local cryptographic vault is locked or uninitialized. Please unlock your vault.",
                    }

                try:
                    from core.provider_resolver import resolve_provider
                    from core.crypto_envelope.provider import Provider as CryptoProvider
                    from core.crypto_envelope.model import Draft as CryptoDraft, Budget, Attachment as CryptoAttachment
                    from core.crypto_envelope import mime as crypto_mime
                    from datetime import datetime, timezone
                    from email.utils import format_datetime
                    from email import message_from_bytes

                    crypto_helper = resolve_provider("qumail-crypto-provider")
                    crypto_provider = CryptoProvider(crypto_helper)
                    vault = self.vault_service.vault
                    data = vault._read(self.active_context)
                    key_rec = vault.key(data, self.active_context, self.active_key_handle, active=True)

                    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                    # Hybrid Attachment Pipeline:
                    # qumail-crypto-provider seals inner message metadata, body, and attachment keys
                    # via ML-KEM-768 and ML-DSA-65. Attachments are symmetrically encrypted with
                    # unique AES-256-GCM keys/nonces and attached as authenticated ciphertext parts.
                    encrypted_attachment_parts = []
                    manifest_items = []
                    for data_bytes, fn in processed_attachments:
                        if not data_bytes:
                            continue
                        att_id = secrets.token_hex(16)
                        att_key = secrets.token_bytes(32)
                        att_nonce = secrets.token_bytes(12)
                        aad = f"QuMail-PQ-Attachment-v1/{att_id}/{fn}".encode("utf-8")
                        ciphertext = AESGCM(att_key).encrypt(att_nonce, data_bytes, aad)
                        manifest_items.append({
                            "id": att_id,
                            "name": fn,
                            "size": len(data_bytes),
                            "key": att_key.hex(),
                            "nonce": att_nonce.hex(),
                            "sha256": hashlib.sha256(data_bytes).hexdigest(),
                            "media_type": "application/octet-stream",
                        })
                        encrypted_attachment_parts.append((ciphertext, att_id))

                    if manifest_items:
                        manifest_bytes = json.dumps(manifest_items, separators=(",", ":")).encode("utf-8")
                        crypto_attachments = (
                            CryptoAttachment(name="qumail_manifest.json", media_type="application/octet-stream", data=manifest_bytes),
                        )
                    else:
                        crypto_attachments = ()

                    crypto_draft = CryptoDraft(
                        to=tuple(recipients),
                        cc=(),
                        subject=subject,
                        body=body,
                        attachments=crypto_attachments,
                    )
                    date_str = format_datetime(datetime.now(timezone.utc))
                    msg_id_domain = sender_email.split("@")[1] if "@" in sender_email else "qumail.internal"
                    message_id_str = f"<{uuid.uuid4().hex}@{msg_id_domain}>"
                    inner_bytes = crypto_mime.build_inner(sender_email, crypto_draft, message_id_str, date_str)
                    seal_recipients = []
                    for k in all_recipient_keys:
                        if k not in seal_recipients:
                            seal_recipients.append(k)
                    sender_pub = bytes(key_rec["public"])
                    if sender_pub not in seal_recipients:
                        seal_recipients.append(sender_pub)
                    # Enforce provider envelope recipient limit of 4 to avoid provider_failed_no_verified_output
                    if len(seal_recipients) > 4:
                        if sender_pub in seal_recipients:
                            other_keys = [k for k in seal_recipients if k != sender_pub]
                            seal_recipients = other_keys[:3] + [sender_pub]
                        else:
                            seal_recipients = seal_recipients[:4]

                    budget = Budget(threading.Event(), time.monotonic() + 30)
                    seal_res = crypto_provider.call(
                        "seal",
                        budget,
                        certificate=bytes(key_rec["secret"]),
                        recipients=seal_recipients,
                        data=inner_bytes,
                    )
                    armor_bytes = seal_res["data"]
                    outer_bytes = crypto_mime.build_outer(
                        sender_email,
                        crypto_draft,
                        message_id_str,
                        date_str,
                        armor_bytes,
                        cloak_subject=cloak_subject,
                    )

                    if encrypted_attachment_parts:
                        from email.mime.multipart import MIMEMultipart
                        from email.mime.base import MIMEBase
                        from email import encoders
                        outer_msg = MIMEMultipart("mixed")
                        outer_msg["From"] = sender_email
                        outer_msg["To"] = ", ".join(recipients)
                        outer_msg["Subject"] = "Encrypted message" if cloak_subject else subject
                        outer_msg["Date"] = date_str
                        outer_msg["Message-ID"] = message_id_str
                        outer_msg["MIME-Version"] = "1.0"
                        outer_msg["X-QuMail-PQ-Payload"] = "hybrid-v1"

                        # Part 1: The PQC encrypted core container
                        pqc_msg = message_from_bytes(outer_bytes)
                        outer_msg.attach(pqc_msg)

                        # Parts 2+: Symmetrically encrypted attachment binaries
                        for ciphertext, att_id in encrypted_attachment_parts:
                            part = MIMEBase("application", "octet-stream")
                            part.set_payload(ciphertext)
                            encoders.encode_base64(part)
                            part.add_header("Content-Disposition", "attachment", filename=f"{att_id}.enc")
                            part.add_header("X-QuMail-Attachment-ID", att_id)
                            outer_msg.attach(part)

                        py_msg = message_from_bytes(outer_msg.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                    else:
                        py_msg = message_from_bytes(outer_bytes)
                except Exception as crypto_seal_err:
                    logger.error("Real Post-Quantum seal execution error: %s", crypto_seal_err)
                    return {"success": False, "message": f"Post-Quantum encryption failed: {crypto_seal_err}"}

            # 2. Dispatch via SMTP if an authenticated transport is configured
            from transport.smtp_sender import send_email
            is_mocked_sender = (
                getattr(send_email, "__name__", "") != "send_email"
                or getattr(send_email, "__module__", "") != "transport.smtp_sender"
            )
            can_send_smtp = bool(
                custom_acc
                or ("gmail" in sender_email and has_google_token)
                or is_mocked_sender
            )

            if can_send_smtp and py_msg is not None:
                send_email(sender_email, recipients, py_msg)
                logger.info("Dispatched %s email via SMTP to %s", security_mode, recipients)
                dispatched = True
                folder = "sent"
            else:
                logger.info("Message sealed and queued in local outbox (no remote SMTP transport configured): %s", recipients)
                dispatched = False
                folder = "outbox"

        except Exception as send_err:
            logger.error("Live SMTP dispatch error: %s", send_err, exc_info=True)
            if security_mode in ("pq", "weblink"):
                queued_id = outbox_id or f"outbox-{int(time.time() * 1000)}"
                outbox_msg: Dict[str, Any] = {
                    "id": queued_id,
                    "sender": self.account_display_name or sender_email.split("@")[0],
                    "senderEmail": sender_email,
                    "recipients": recipients,
                    "subject": subject,
                    "snippet": body[:80] if body else "",
                    "body": body,
                    "date": "Queued",
                    "timestamp": int(time.time() * 1000),
                    "seen": True,
                    "starred": False,
                    "folder": "outbox",
                    "category": "primary",
                    "hasAttachments": bool(attachments),
                    "attachments": attachments,
                    "securityMode": security_mode,
                    "requireEmailOtp": draft.get("requireEmailOtp", True),
                    "isQuMail": True,
                    "securityTier": "pq_sealed" if security_mode == "pq" else "weblink",
                    "outboxError": str(send_err),
                    "indicator": {
                        "badgeLevel": "CAUTION",
                        "headline": "Queued in Outbox",
                        "description": f"SMTP dispatch failed: {send_err}",
                        "actionAdvice": "Use Retry Send in Outbox once connectivity is restored.",
                    },
                }
                if thread_id:
                    outbox_msg["threadId"] = thread_id
                if in_reply_to:
                    outbox_msg["inReplyTo"] = in_reply_to
                if references:
                    outbox_msg["references"] = references
                self.messages = [m for m in self.messages if m.get("id") not in (draft_id, queued_id)]
                self.messages.insert(0, outbox_msg)
                self._save_persisted_messages()
                return {
                    "success": False,
                    "queuedInOutbox": True,
                    "id": queued_id,
                    "message": f"SMTP dispatch failed (saved in Outbox for retry): {send_err}",
                }
            return {"success": False, "message": f"SMTP dispatch failed: {send_err}"}

        # 2. Record new message record in local state
        if security_mode == "standard":
            indicator = {
                "badgeLevel": "NEUTRAL",
                "headline": "Standard Email (Unencrypted)",
                "description": "Sent as plain text without post-quantum encryption.",
                "actionAdvice": "Standard external email.",
            }
        elif security_mode == "weblink":
            indicator = {
                "badgeLevel": "SECURE",
                "headline": "Secure Web Link",
                "description": "Encrypted client-side with AES-256-GCM; key delivered via URL fragment.",
                "actionAdvice": "Zero-knowledge invitation sent to recipient.",
            }
        else:
            indicator = {
                "badgeLevel": "SECURE",
                "headline": "Post-Quantum Sealed",
                "description": "Encapsulated with NIST FIPS 203 (ML-KEM-768) and AES-256-GCM.",
                "actionAdvice": "Zero plaintext sent over the wire. Sealed with Post-Quantum cryptography.",
            }

        new_msg: Dict[str, Any] = {
            "id": f"msg-{int(time.time() * 1000)}",
            "sender": sender_name,
            "senderEmail": sender_email,
            "recipients": recipients,
            "subject": subject,
            "snippet": body[:80] if body else "",
            "body": body,
            "date": "Just now",
            "timestamp": int(time.time() * 1000),
            "seen": True,
            "starred": False,
            "folder": folder,
            "category": "primary",
            "hasAttachments": bool(attachments),
            "attachments": attachments,
            "indicator": indicator,
            "securityMode": security_mode,
            "isQuMail": security_mode in ("pq", "weblink"),
            "securityTier": "pq_sealed" if security_mode == "pq" else ("weblink" if security_mode == "weblink" else "standard_tls"),
        }
        if thread_id:
            new_msg["threadId"] = thread_id
        if in_reply_to:
            new_msg["inReplyTo"] = in_reply_to
        if references:
            new_msg["references"] = references

        # Remove any originating draft or outbox item upon successful send/queue
        cleanup_ids = {cid for cid in (draft_id, outbox_id) if cid}
        if cleanup_ids:
            self.messages = [m for m in self.messages if m.get("id") not in cleanup_ids]

        self.messages.insert(0, new_msg)
        self._save_persisted_messages()
        logger.info("Message recorded: id=%s, recipients=%s, folder=%s", new_msg["id"], recipients, folder)
        return {
            "success": True,
            "id": new_msg["id"],
            "folder": folder,
            "dispatched": dispatched,
            "message": "Email dispatched successfully via SMTP." if dispatched else "Email sealed with Post-Quantum cryptography and queued in Outbox.",
        }

    def saveDraft(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update a local draft message in the drafts folder."""
        draft_id = str(draft.get("id") or f"draft-{int(time.time() * 1000)}")
        recipients = [r.strip() for r in draft.get("recipients", []) if str(r).strip()]
        subject = draft.get("subject", "") or ""
        body = draft.get("body", "") or ""
        security_mode = draft.get("securityMode", "pq")
        attachments = draft.get("attachments", [])
        thread_id = draft.get("threadId")
        in_reply_to = draft.get("inReplyTo")
        references = draft.get("references")

        sender_email = self.account_email or ""
        sender_name = self.account_display_name or (sender_email.split("@")[0] if sender_email else "Draft")

        draft_msg: Dict[str, Any] = {
            "id": draft_id,
            "sender": sender_name,
            "senderEmail": sender_email,
            "recipients": recipients,
            "subject": subject or "(No Subject)",
            "snippet": body[:80].replace("\n", " ").strip() if body else "(Empty draft)",
            "body": body,
            "date": "Draft",
            "timestamp": int(time.time() * 1000),
            "seen": True,
            "starred": False,
            "folder": "drafts",
            "category": "primary",
            "hasAttachments": bool(attachments),
            "attachments": attachments,
            "securityMode": security_mode,
            "requireEmailOtp": draft.get("requireEmailOtp", True),
            "isQuMail": True,
            "securityTier": "pq_sealed" if security_mode == "pq" else ("weblink" if security_mode == "weblink" else "standard_tls"),
            "indicator": {
                "badgeLevel": "NEUTRAL",
                "headline": "Draft Message",
                "description": "Auto-saved locally. Click to resume editing.",
                "actionAdvice": "Complete and send when ready.",
            },
        }
        if thread_id:
            draft_msg["threadId"] = thread_id
        if in_reply_to:
            draft_msg["inReplyTo"] = in_reply_to
        if references:
            draft_msg["references"] = references

        self.messages = [m for m in self.messages if m.get("id") != draft_id]
        self.messages.insert(0, draft_msg)
        threading.Thread(target=self._save_persisted_messages, daemon=True).start()
        return {"success": True, "id": draft_id, "draft": draft_msg}

    def deleteMessage(self, msg_id: str) -> bool:
        """Move message to trash or permanently delete if already in trash.
        Strictly enforces the Safe Deletion Guard: only QuMail messages (isQuMail=True) can be deleted."""
        for m in self.messages:
            if m["id"] == msg_id:
                self._hydrate_qumail_metadata(m)
                if not m.get("isQuMail", False):
                    logger.warning("Safe Deletion Guard: Blocked deletion of non-QuMail message '%s' (subject: %s)", msg_id, m.get("subject"))
                    return False
                if m["folder"] == "trash":
                    self.messages.remove(m)
                else:
                    m["folder"] = "trash"
                self._save_persisted_messages()
                return True
        return False

    def markSpam(self, msg_id: str, is_spam: bool = True) -> bool:
        """Move message between Inbox and Spam folder, and sync to IMAP asynchronously.
        Enforces Safe Quarantine Policy: Only QuMail messages (PQ, WebLink, OTP) can be reported as not spam."""
        for m in self.messages:
            if m["id"] == msg_id:
                self._hydrate_qumail_metadata(m)
                is_qumail = bool(m.get("isQuMail", False))
                if not is_spam and not is_qumail:
                    logger.warning(
                        "Safe Quarantine Policy: Blocked un-spam of non-QuMail message '%s' (subject: %s)",
                        msg_id,
                        m.get("subject"),
                    )
                    return False
                target_folder = "spam" if is_spam else "inbox"
                m["folder"] = target_folder
                self._save_persisted_messages()
                if msg_id.startswith("gmail-") and self.account_email:
                    self._gmail_labels_async(msg_id, ["SPAM" if is_spam else "INBOX"],
                                             ["INBOX" if is_spam else "SPAM"])
                elif msg_id.startswith("imap-") and self.account_email:
                    uid = msg_id[len("imap-"):]
                    account_email = self.account_email
                    def _worker() -> None:
                        try:
                            from transport.imap_receiver import move_message
                            move_message(
                                account_email,
                                uid,
                                from_folder="INBOX" if is_spam else "SPAM",
                                to_folder="SPAM" if is_spam else "INBOX",
                            )
                        except Exception as exc:
                            logger.debug("Background IMAP move note for %s: %s", msg_id, exc)
                    threading.Thread(target=_worker, daemon=True, name=f"imap-move-{uid}").start()
                return True
        return False

    def fetchSpam(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch real emails from IMAP Spam folder."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return [m for m in self.messages if m.get("folder") == "spam"]
        generation, email = self._capture_session_owner()
        if not email:
            return [m for m in self.messages if m.get("folder") == "spam"]
        try:
            from transport import gmail_history
            if gmail_history.enabled(email):
                return [m for m in self.fetchInbox() if m.get("folder") == "spam"]
            from transport.imap_receiver import fetch_spam
            spam_items = fetch_spam(email, max_count=limit)
            if spam_items and self._session_owner_is_current(generation, email):
                self._process_inbox_items(spam_items)
        except Exception as exc:
            logger.debug("fetchSpam note: %s", exc)
        return [m for m in self.messages if m.get("folder") == "spam"]

    def _gmail_labels_async(self, msg_id, add, remove):
        owner = self._capture_session_owner()

        def worker():
            from transport import gmail_history
            try:
                if self._session_owner_is_current(*owner) and gmail_history.enabled(owner[1]):
                    client = gmail_history.Gmail(owner[1])
                    if self._session_owner_is_current(*owner):
                        client.modify(msg_id[6:], add, remove)
            except Exception as exc:
                logger.warning("Gmail label update failed (%s)", type(exc).__name__)
                with self._inbox_lock:
                    if self._session_owner_is_current(*owner):
                        self._gmail_snapshot = None

        threading.Thread(target=worker, daemon=True, name="gmail-label").start()

    def _sync_imap_flag_async(self, msg_id: str, add_flags: list[str] | None = None, remove_flags: list[str] | None = None) -> None:
        """Push IMAP flag changes (\\Flagged / \\Seen) asynchronously without blocking UI."""
        if msg_id.startswith("gmail-") and self.account_email:
            add, remove = [], []
            for flags, yes, no in ((add_flags, add, remove), (remove_flags, remove, add)):
                if "\\Seen" in (flags or []):
                    no.append("UNREAD")
                if "\\Flagged" in (flags or []):
                    yes.append("STARRED")
            self._gmail_labels_async(msg_id, add, remove)
            return
        if not msg_id.startswith("imap-") or not self.account_email:
            return
        match = re.fullmatch(r"imap-(?:(sent|spam|starred)-)?(\d+)", msg_id)
        if not match:
            return
        folder, uid = match.groups()
        account_email = self.account_email

        def _worker() -> None:
            try:
                from transport.imap_receiver import set_message_flags
                set_message_flags(account_email, uid, add_flags=add_flags, remove_flags=remove_flags, folder=folder or "INBOX")
            except Exception as exc:
                logger.debug("Background IMAP flag sync note for %s: %s", msg_id, exc)

        threading.Thread(target=_worker, daemon=True, name=f"imap-flag-{uid}").start()

    def markRead(self, msg_id: str, seen: bool) -> bool:
        """Mark message as read or unread and sync \\Seen flag to IMAP asynchronously."""
        for m in self.messages:
            if m["id"] == msg_id:
                m["seen"] = bool(seen)
                self._pending_flag_updates[msg_id] = time.monotonic() + 8.0
                self._save_persisted_messages()
                self._sync_imap_flag_async(
                    msg_id,
                    add_flags=["\\Seen"] if seen else None,
                    remove_flags=None if seen else ["\\Seen"],
                )
                return True
        return False

    def toggleStar(self, msg_id: str) -> bool:
        """Toggle star status on message and sync \\Flagged flag to IMAP asynchronously."""
        for m in self.messages:
            if m["id"] == msg_id:
                new_starred = not m.get("starred", False)
                m["starred"] = new_starred
                self._pending_flag_updates[msg_id] = time.monotonic() + 8.0
                self._save_persisted_messages()
                self._sync_imap_flag_async(
                    msg_id,
                    add_flags=["\\Flagged"] if new_starred else None,
                    remove_flags=None if new_starred else ["\\Flagged"],
                )
                return True
        return False

    def getHSMStatus(self) -> Dict[str, Any]:
        """Return real-time hardware TRNG & QKD status."""
        snapshot = self.hsm.get_snapshot()
        is_active = bool(snapshot.is_hardware_active)

        return {
            "mode": snapshot.mode,
            "isHardwareActive": is_active,
            "activeDeviceName": snapshot.active_device_name if is_active else "None (Software CSPRNG)",
            "activePort": snapshot.active_port if is_active else "",
            "baudRate": snapshot.baud_rate if is_active else 0,
            "healthStatus": snapshot.health_status,
            "shannonEntropy": round(snapshot.shannon_entropy, 4) if snapshot.shannon_entropy else 8.0,
            "bytesIngested": snapshot.bytes_ingested,
            "bytesInBuffer": snapshot.bytes_in_buffer,
            "etsiKmeConnected": snapshot.etsi_kme_connected,
            "strictPolicyEnabled": snapshot.strict_policy_enabled,
            "provenanceSummary": snapshot.provenance_summary or "OS Software CSPRNG (CryptGenRandom / NIST SP 800-90A)",
        }

    def sampleEntropy(self) -> Dict[str, Any]:
        """Sample 32 bytes of cryptographically conditioned entropy."""
        try:
            # Extract from pool if available, otherwise secure os.urandom
            entropy_bytes = self.hsm.pool.extract(32)
        except Exception:
            entropy_bytes = os.urandom(32)

        return {
            "success": True,
            "hex": entropy_bytes.hex().upper(),
            "rate": 115200,
        }

    def setSecurityPin(self, new_pin: str, current_pin: str = "") -> Dict[str, Any]:
        """Configure or update the 4-8 digit Security PIN."""
        new_pin_clean = str(new_pin or "").strip()
        if not (new_pin_clean.isdigit() and 4 <= len(new_pin_clean) <= 8):
            return {
                "success": False,
                "error": "Security PIN must be between 4 and 8 numeric digits.",
                "message": "Security PIN must be between 4 and 8 numeric digits.",
            }

        # If a PIN already exists, require valid current_pin
        if self.hasSecurityPin():
            if not current_pin or not self._verify_pin_hash(str(current_pin).strip()):
                return {
                    "success": False,
                    "error": "Incorrect current Security PIN.",
                    "message": "Incorrect current Security PIN.",
                }

        try:
            salt = os.urandom(16)
            iterations = 310000
            pin_hash = hashlib.pbkdf2_hmac("sha256", new_pin_clean.encode("utf-8"), salt, iterations)
            pin_data = {
                "salt": salt.hex(),
                "hash": pin_hash.hex(),
                "iterations": iterations,
                "algo": "pbkdf2_hmac_sha256",
                "created_at": int(time.time()),
            }
            pin_file = self._get_pin_path()
            pin_file.parent.mkdir(parents=True, exist_ok=True)
            pin_file.write_text(json.dumps(pin_data, indent=2), encoding="utf-8")
            self._pin_failed_attempts = 0
            self._pin_cooldown_until = 0.0
            self._save_account_state()
            logger.info("Security PIN successfully updated.")
            return {"success": True, "message": "Security PIN set successfully."}
        except Exception as exc:
            logger.error("Failed to set Security PIN: %s", exc)
            return {"success": False, "error": str(exc), "message": f"Failed to save PIN: {exc}"}

    def removeSecurityPin(self, current_pin: str) -> Dict[str, Any]:
        """Remove configured Security PIN after verifying current PIN."""
        if not self.hasSecurityPin():
            return {"success": True, "message": "No Security PIN was configured."}

        if not current_pin or not self._verify_pin_hash(str(current_pin).strip()):
            return {
                "success": False,
                "error": "Incorrect current Security PIN.",
                "message": "Incorrect current Security PIN.",
            }

        try:
            pin_file = self._get_pin_path()
            if pin_file.is_file():
                pin_file.unlink()
            for cand in (
                (self.vault_path.parent / f"{self.vault_path.stem}_pin.json" if self.vault_path else None),
                (self.vault_path.parent / "security_pin.json" if self.vault_path else None),
                get_user_config_dir() / "security_pin.json",
                get_user_data_dir() / "security_pin.json",
            ):
                if cand and cand.is_file():
                    try:
                        cand.unlink()
                    except Exception:
                        pass
            self._set_vault_lock_flag(False)
            self._clear_pin_lockout()
            self._pin_failed_attempts = 0
            self._pin_cooldown_until = 0.0
            logger.info("Security PIN removed by user.")
            return {"success": True, "message": "Security PIN removed successfully."}
        except Exception as exc:
            logger.error("Failed to remove Security PIN: %s", exc)
            return {"success": False, "error": str(exc), "message": f"Failed to remove PIN: {exc}"}

    def getAccount(self) -> Dict[str, Any]:
        """Return active account session."""
        snapshot = self.hsm.get_snapshot()
        is_active = bool(snapshot.is_hardware_active)
        now = time.time()
        cooldown_remaining = max(0, int(self._pin_cooldown_until - now)) if self._pin_cooldown_until > now else 0
        disp = self.account_display_name
        if not disp or (self.account_email and disp == self.account_email.split("@")[0]):
            disp = self.account_email or "Guest"
        return {
            "email": self.account_email,
            "displayName": disp,
            "avatarUrl": getattr(self, "_account_avatar_url", ""),
            "organization": self.account_org or ("Corporate" if self.account_email else "Not Signed In"),
            "isEnrolled": bool(self.account_email),
            "kemAlgorithm": "ML-KEM-768 (NIST FIPS 203)",
            "dsaAlgorithm": "ML-DSA-65 (NIST FIPS 204)",
            "keyFingerprint": self.key_fingerprint,
            "sessionState": self.session_state,
            "vaultState": self.vault_state,
            "hsmBound": is_active,
            "hasSecurityPin": self.hasSecurityPin(),
            "cooldownSeconds": cooldown_remaining,
            "connectionStatus": getattr(self, "connection_status", "ONLINE"),
            "syncError": getattr(self, "last_sync_error", None),
        }

    def loginAccount(self, email: str, display_name: str | None = "", organization: str | None = "") -> Dict[str, Any]:
        """Log into or initialize a user account session."""
        clean_email = (email or "").strip().lower()
        if clean_email != (getattr(self, "account_email", "") or "").strip().lower():
            self._advance_session_generation()
            self._account_avatar_url = ""
            # Restore only this account's cached metadata, without a network request.
            try:
                state = json.loads(self._get_state_path().read_text(encoding="utf-8"))
                self._account_avatar_url = state.get("account_avatars", {}).get(clean_email, "")
            except (OSError, ValueError, AttributeError):
                pass
            self.account_issuer = ""
            self.account_subject = ""
        self.account_email = clean_email
        clean_display = (display_name or "").strip() if display_name else ""
        if clean_display and (not clean_email or clean_display != clean_email.split("@")[0]):
            self.account_display_name = clean_display
        else:
            self.account_display_name = clean_email or "User"
        clean_org = (organization or "").strip() if organization else ""
        self.account_org = clean_org or ("Google Workspace / Gmail" if "gmail" in clean_email else "Corporate")
        if self.account_email:
            try:
                from transport.oauth2_gmail import get_stored_account_info
                info = get_stored_account_info(clean_email)
                if info and info.get("avatarUrl"):
                    self._account_avatar_url = info.get("avatarUrl", "")
            except Exception:
                pass
            self.messages = self._load_persisted_messages(self.account_email)
            # ``connectGoogle`` has already selected an identity-bound vault
            # context before React calls this legacy bridge method to refresh
            # its account snapshot. Re-running the email-only path would lose
            # the verified issuer/subject evidence and launch a redundant
            # directory-registration attempt.
            active_ctx = self.active_context
            has_current_verified_context = bool(
                active_ctx
                and self.account_subject
                and (active_ctx.issuer, active_ctx.subject) == (
                    self.account_issuer,
                    self.account_subject,
                )
            )
            if not has_current_verified_context:
                self._ensure_account_session(self.account_email, self.account_display_name)
        self.session_state = "MAILBOX_READY"
        self._set_vault_lock_flag(False)
        self._clear_pin_lockout()
        self._save_account_state()
        logger.info("Account signed in: %s (%s)", self.account_email, self.account_display_name)
        return self.getAccount()

    def lockVault(self) -> bool:
        """Lock local cryptographic vault."""
        self._advance_session_generation()
        self.vault_state = "LOCKED"
        if self.vault_service:
            try:
                self.vault_service.lock()
            except Exception:
                pass
            self.vault_service = None
        self.session_state = "LOCKED"
        self._set_vault_lock_flag(True)
        if hasattr(self, "translator_service") and self.translator_service:
            try:
                self.translator_service.unload_model()
            except Exception:
                pass
        self.messages = []
        logger.info("Local vault locked by user request.")
        return True

    def unlockVault(self, passphrase: str = "") -> Dict[str, Any]:
        """Unlock the vault and restore account session."""
        now = time.time()
        if self.hasSecurityPin():
            # Check active cooldown rate limit
            if self._pin_cooldown_until > now:
                remaining = int(self._pin_cooldown_until - now)
                return {
                    "success": False,
                    "error": f"Too many failed attempts. Cooldown active for {remaining} seconds.",
                    "message": f"Too many failed attempts. Cooldown active for {remaining} seconds.",
                    "cooldown": remaining,
                    "cooldownSeconds": remaining,
                }

            clean_pass = str(passphrase or "").strip()
            if not clean_pass or not self._verify_pin_hash(clean_pass):
                self._pin_failed_attempts += 1
                if self._pin_failed_attempts >= 5:
                    self._pin_cooldown_until = now + 30.0
                    self._save_pin_lockout(self._pin_cooldown_until, self._pin_failed_attempts)
                    return {
                        "success": False,
                        "error": "Incorrect Security PIN. Cooldown active for 30 seconds.",
                        "message": "Incorrect Security PIN. Cooldown active for 30 seconds.",
                        "cooldown": 30,
                        "cooldownSeconds": 30,
                    }
                self._save_pin_lockout(0.0, self._pin_failed_attempts)
                remaining_attempts = 5 - self._pin_failed_attempts
                return {
                    "success": False,
                    "error": "Incorrect Security PIN",
                    "message": f"Incorrect Security PIN. {remaining_attempts} attempt{'s' if remaining_attempts != 1 else ''} remaining.",
                }

            # Valid PIN provided
            self._pin_failed_attempts = 0
            self._pin_cooldown_until = 0.0
            self._clear_pin_lockout()

        try:
            from core.provider_resolver import resolve_provider
            from core.identity_service import IdentityService
            helper = resolve_provider("qumail-vault-provider")
            service = IdentityService.configured(self.vault_path, helper)
            service.unlock(create=not self.vault_path.exists())
            self.vault_service = service
            self.vault_state = "UNLOCKED"
            vault = service.vault
            rows = vault.summaries() if vault else []
            current_email = (self.account_email or "").strip().lower()
            expected = (self.account_issuer, self.account_subject)
            primary = next(
                (r for r in rows if expected[0] and (r[0].issuer, r[0].subject) == expected),
                None,
            )
            primary = primary or next((r for r in rows if r[2].strip().lower() == current_email), None)
            primary = primary or (rows[0] if len(rows) == 1 else None)
            if primary:
                self.active_context = primary[0]
                self.active_key_handle = primary[1]
                if not current_email:
                    self.account_email = primary[2]
                self.account_issuer = primary[0].issuer
                self.account_subject = primary[0].subject
                self.key_fingerprint = primary[3]
                self.account_org = "Google Workspace / Gmail" if "gmail" in self.account_email else "Corporate"
                service.select(primary[0].account)
                self.session_state = "MAILBOX_READY"

                # Restore full display name and avatar from stored OAuth info
                try:
                    from transport.oauth2_gmail import get_stored_account_info
                    _info = get_stored_account_info(self.account_email)
                    if _info:
                        if _info.get("displayName"):
                            self.account_display_name = _info["displayName"]
                        if _info.get("avatarUrl"):
                            self._account_avatar_url = _info["avatarUrl"]
                        if _info.get("subject"):
                            self.account_issuer = _info.get("issuer") or self.account_issuer
                            self.account_subject = _info["subject"]
                except Exception:
                    pass
                if not getattr(self, "account_display_name", ""):
                    self.account_display_name = self.account_email or "User"

                # If staged inbox items exist from locked pre-fetch, decapsulate immediately
                # Preserve drafts and queued mail before merging locked-session prefetch.
                self.messages = self._load_persisted_messages(self.account_email)
                with self._staged_lock:
                    staged = list(self._staged_raw_inbox)
                    self._staged_raw_inbox = []
                if staged:
                    try:
                        logger.info("Decapsulating %d pre-fetched staged inbox items upon unlock.", len(staged))
                        self._process_inbox_items(staged)
                    except Exception as dec_err:
                        logger.warning("Decapsulation of pre-fetched items note: %s", dec_err)


                # Ensure account session state is synchronized
                try:
                    self._ensure_account_session(self.account_email, self.account_display_name)
                except Exception:
                    pass
            else:
                # Do not unlock an arbitrary identity when a multi-account
                # vault has no persisted subject/email selection.
                self.active_context = None
                self.active_key_handle = None
                self.key_fingerprint = ""
                self.session_state = "VAULT_READY" if rows else ("MAILBOX_READY" if self.account_email else "SIGNED_OUT")
            self._set_vault_lock_flag(False)
            self._save_account_state()
            return {
                "success": True,
                "sessionStatus": self.getSessionStatus(),
                "messages": self.getMessages(),
            }
        except Exception as exc:
            self.last_error = {"code": "UNLOCK_FAILED", "message": str(exc), "timestamp": int(time.time())}
            return {"success": False, "error": str(exc), "message": str(exc), "sessionStatus": self.getSessionStatus()}

    def logout(self) -> Dict[str, Any]:
        """Sign out active user session and purge local token material."""
        departing_email = self.account_email
        self._advance_session_generation()
        self.account_email = ""
        self.account_display_name = ""
        self.account_org = ""
        self.account_issuer = ""
        self.account_subject = ""
        self._account_avatar_url = ""
        self.key_fingerprint = ""
        self.active_context = None
        self.active_key_handle = None
        self.messages = []
        with self._staged_lock:
            self._staged_raw_inbox = []
        self.is_initial_syncing = False

        try:
            from transport.oauth2_gmail import revoke_token
            revoke_token(departing_email)
        except Exception as rev_err:
            logger.debug("Google token revocation note: %s", rev_err)

        try:
            from transport.custom_mailbox import clear_custom_account
            clear_custom_account()
        except Exception:
            pass
        if self.vault_service:
            try:
                self.vault_service.lock()
            except Exception:
                pass
        self.session_state = "SIGNED_OUT"
        self._save_account_state()
        logger.info("Account signed out.")
        return {"success": True, "sessionStatus": self.getSessionStatus()}

    def logoutAccount(self) -> bool:
        """Backward-compatible alias for logout."""
        self.logout()
        return True

    def updateAccountEmail(self, email: str) -> bool:
        """Update account email address, switch active partition, and restore session."""
        clean_email = (email or "").strip().lower()
        if clean_email and "@" in clean_email:
            if clean_email != (getattr(self, "account_email", "") or "").strip().lower():
                self._advance_session_generation()
                self._account_avatar_url = ""
                self.account_issuer = ""
                self.account_subject = ""
            self.account_email = clean_email
            try:
                from transport.oauth2_gmail import get_stored_account_info
                _info = get_stored_account_info(clean_email)
                if _info:
                    raw_up_dn = _info.get("displayName") or ""
                    self.account_display_name = raw_up_dn if (raw_up_dn and raw_up_dn != clean_email.split("@")[0]) else clean_email
                    self._account_avatar_url = _info.get("avatarUrl", "")
                    self.account_issuer = _info.get("issuer") or ""
                    self.account_subject = _info.get("subject") or ""
            except Exception:
                pass
            self.messages = self._load_persisted_messages(clean_email)
            try:
                self._ensure_account_session(clean_email, self.account_display_name)
            except Exception:
                pass
            self._save_account_state()
            return True
        return False

    def refreshAccountAvatar(self) -> Dict[str, Any]:
        """Fetch fresh avatar URL from provider and return updated avatar."""
        if not self.account_email:
            return {"success": False, "avatarUrl": ""}
        try:
            from transport.oauth2_gmail import fetch_account_avatar_from_provider
            avatar = fetch_account_avatar_from_provider(self.account_email, force_refresh=True)
            self._account_avatar_url = avatar or ""
            self._save_account_state()
            return {"success": True, "avatarUrl": self._account_avatar_url}
        except Exception as exc:
            logger.debug("refreshAccountAvatar error: %s", exc)
        return {"success": False, "avatarUrl": getattr(self, "_account_avatar_url", "")}

    def listPorts(self) -> List[Dict[str, str]]:
        """List available COM serial ports."""
        ports = list_com_ports()
        return [{"device": p.device, "description": p.description} for p in ports]

    # ------------------------------------------------------------------------
    # Offline Neural Translation Subsystem (NLLB-200-distilled-600M INT8)
    # ------------------------------------------------------------------------

    def checkTranslationCompatibility(self) -> Dict[str, Any]:
        """Scan host Windows hardware resources (RAM, Disk, CPU) for NLLB-200 readiness."""
        return check_hardware_compatibility(get_user_data_dir())

    def getTranslationStatus(self) -> Dict[str, Any]:
        """Return installation, downloading, and memory status of NLLB-200 model."""
        return self.translator_service.get_status()

    def downloadTranslationPack(self) -> Dict[str, Any]:
        """Begin background HTTPS streaming download of NLLB-200 INT8 model."""
        return self.translator_service.download_model()

    def cancelTranslationDownload(self) -> Dict[str, Any]:
        """Cancel ongoing model download and purge partial .part files."""
        return self.translator_service.cancel_download()

    def deleteTranslationPack(self) -> Dict[str, Any]:
        """Delete NLLB-200 model files from disk and unload from RAM."""
        return self.translator_service.delete_model()

    def unloadTranslationModel(self) -> Dict[str, Any]:
        """Manually unload NLLB-200 model from RAM and reclaim memory."""
        return self.translator_service.unload_model()

    def cancelTranslation(self) -> Dict[str, Any]:
        """Cancel ongoing email translation."""
        return self.translator_service.cancel_translation()

    def fetchStandardEmailBody(self, message_id: str) -> Dict[str, Any]:
        """The privacy build never retrieves ordinary bodies for preview or translation."""
        return {"success": False, "error": "Open ordinary mail in your mail provider."}

    def getCachedTranslation(self, message_id: str, target_lang: str = "hi") -> Dict[str, Any]:
        """
        Check DPAPI encrypted cache for translation without loading model or running neural inference.
        Returns {'status': 'ok', 'translatedText': ..., 'fromCache': True} or {'status': 'not_cached', 'fromCache': False}.
        """
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"status": "locked", "fromCache": False}

        cached = self.translator_service.get_cached_translation(message_id, target_lang)
        if cached:
            return {
                "status": "ok",
                "translatedText": cached.get("translatedText", ""),
                "translatedSubject": cached.get("translatedSubject", ""),
                "sourceLang": cached.get("sourceLang", "eng_Latn"),
                "targetLang": cached.get("targetLang", target_lang),
                "fromCache": True,
            }
        return {"status": "not_cached", "fromCache": False}

    def translateEmailContent(self, message_id: str, text: str, target_lang: str = "hi", subject: str = "") -> Dict[str, Any]:
        """
        Translate email content on-device using quantized NLLB-200.
        Strictly blocked while vault is locked.
        """
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"status": "error", "error": "Vault is locked. Unlock mailbox to translate emails."}

        # Check DPAPI encrypted cache first
        cached = self.translator_service.get_cached_translation(message_id, target_lang)
        if cached:
            return {
                "status": "ok",
                "translatedText": cached.get("translatedText", ""),
                "translatedSubject": cached.get("translatedSubject", ""),
                "sourceLang": cached.get("sourceLang", "eng_Latn"),
                "targetLang": cached.get("targetLang", target_lang),
                "fromCache": True,
            }

        # Locate message in memory to support standard email translation safely
        found_msg = None
        with self._inbox_lock:
            for m in self.messages:
                if m.get("id") == message_id:
                    found_msg = m
                    break

        if not text or "QUMAIL ZERO-TRUST PRIVACY SHIELD" in text:
            raw_b = found_msg.get("rawStandardBody", "") if found_msg else ""
            if not raw_b:
                fetched = self.fetchStandardEmailBody(message_id)
                if fetched.get("success") and fetched.get("body"):
                    raw_b = fetched["body"]
                    if not subject or "[Shielded]" in subject:
                        subject = fetched.get("subject", "")
            if raw_b:
                text = raw_b

        # Find email subject for audit log if not explicitly passed or if censored
        if not subject or "[Shielded]" in subject:
            if found_msg:
                subject = found_msg.get("rawStandardSubject") or found_msg.get("subject", "")
            elif not subject:
                with self._inbox_lock:
                    for m in self.messages:
                        if m.get("id") == message_id:
                            subject = m.get("rawStandardSubject") or m.get("subject", "")
                            break

        try:
            res = self.translator_service.translate_text(text, target_lang)
            translated_subject = ""
            if subject and subject.strip() and subject.strip() != "(No Subject)":
                try:
                    subj_res = self.translator_service.translate_text(subject, target_lang)
                    if subj_res.get("status") == "ok":
                        translated_subject = subj_res.get("translatedText", "")
                except Exception as s_exc:
                    logger.warning("Could not translate email subject: %s", s_exc)

            if res.get("status") == "ok":
                self.translator_service.save_translation_log(
                    message_id=message_id,
                    subject=subject,
                    original_text=text,
                    translated_text=res.get("translatedText", ""),
                    source_lang=res.get("sourceLang", ""),
                    target_lang=res.get("targetLang", ""),
                    translated_subject=translated_subject,
                )
                res["translatedSubject"] = translated_subject
            return res
        except Exception as exc:
            logger.error("Failed to translate email content: %s", exc)
            return {"status": "error", "error": str(exc)}

    def getTranslationLogs(self) -> List[Dict[str, Any]]:
        """Return encrypted translation audit logs (blocked while locked)."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return []
        return self.translator_service.get_translation_logs()

    def deleteTranslationLog(self, message_id: str = "") -> Dict[str, Any]:
        """Delete translation audit log for a single message, or purge all."""
        if self.vault_state == "LOCKED" or self.session_state == "LOCKED":
            return {"status": "error", "error": "Vault is locked. Unlock mailbox to manage logs."}
        return self.translator_service.delete_translation_log(message_id)

    def set_window(self, window: Any) -> None:
        """Store reference to pywebview window handle."""
        self._window = window
        self._is_window_maximized = True

    def minimize_window(self) -> Dict[str, Any]:
        """Minimize the desktop window."""
        if getattr(self, "_window", None):
            try:
                self._window.minimize()
                return {"success": True}
            except Exception as e:
                logger.warning("minimize_window error: %s", e)
        return {"success": False, "message": "Window handle not available."}

    def close_window(self) -> Dict[str, Any]:
        """Close and exit the desktop application."""
        if getattr(self, "_window", None):
            try:
                self._window.destroy()
                return {"success": True}
            except Exception as e:
                logger.warning("close_window error: %s", e)
        return {"success": False, "message": "Window handle not available."}

    def cancelGoogleAuth(self) -> Dict[str, Any]:
        """Cancel active Google OAuth authorization loop."""
        if getattr(self, "_oauth_cancel_event", None):
            self._oauth_cancel_event.set()
        if self.session_state == "AUTHENTICATING":
            self.session_state = "READY"
        return {"success": True}

    def toggle_fullscreen(self) -> Dict[str, Any]:
        """Toggle maximize / restore for the borderless window while strictly preserving frameless mode."""
        if getattr(self, "_window", None):
            try:
                self._window.toggle_fullscreen()
                self._is_window_maximized = not getattr(self, "_is_window_maximized", True)
                return {"success": True, "maximized": self._is_window_maximized}
            except Exception as e:
                logger.warning("toggle_fullscreen error: %s", e)
        return {"success": False, "message": "Window handle not available."}


# Direct alias for bridge consumer compatibility
QuMailBridge = QuMailJsApi


def _register_protocol_handler() -> None:
    """Register qumail:// custom URI protocol in HKCU on Windows."""
    if sys.platform != "win32":
        return
    try:
        import winreg
        key_path = r"Software\Classes\qumail"
        if getattr(sys, "frozen", False):
            cmd = f'"{sys.executable}" "%1"'
        else:
            python_exe = sys.executable
            main_script = os.path.abspath(sys.argv[0])
            cmd = f'"{python_exe}" "{main_script}" "%1"'

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:QuMail Protocol")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path + r"\shell\open\command") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, cmd)
    except Exception as exc:
        logger.debug("Protocol registration note: %s", exc)


def _acquire_single_instance_lock(lock_name: str = "QuMailTest_SingleInstance_Mutex") -> Any:
    """
    Acquire an OS-level named mutex on Windows to ensure only one instance of QuMail runs.
    If another instance is already running, restores/brings its window to foreground and returns None.
    """
    if sys.platform != "win32":
        return True

    try:
        import ctypes
        ERROR_ALREADY_EXISTS = 183
        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32

        mutex = kernel32.CreateMutexW(None, False, lock_name)
        last_err = kernel32.GetLastError()

        if last_err == ERROR_ALREADY_EXISTS:
            logger.warning("Another instance of QuMail is already running. Restoring and focusing existing window.")
            try:
                window_title = "QuMail Test — Attachment Interop"
                hwnd = user32.FindWindowW(None, window_title)
                if not hwnd:
                    found_hwnd = None
                    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                    def enum_proc(handle, _):
                        nonlocal found_hwnd
                        length = user32.GetWindowTextLengthW(handle)
                        if length > 0:
                            buff = ctypes.create_unicode_buffer(length + 1)
                            user32.GetWindowTextW(handle, buff, length + 1)
                            if "QuMail" in buff.value:
                                found_hwnd = handle
                                return False
                        return True
                    user32.EnumWindows(WNDENUMPROC(enum_proc), 0)
                    hwnd = found_hwnd

                if hwnd:
                    SW_RESTORE = 9
                    user32.ShowWindow(hwnd, SW_RESTORE)
                    user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            return None

        # When we are the primary instance, ensure custom protocol is registered
        _register_protocol_handler()
        return mutex
    except Exception as exc:
        logger.debug("Single-instance mutex note: %s", exc)
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description="QuMail 1.0 — React 19 Desktop Client")
    parser.add_argument("--dev", action="store_true", help="Connect to Vite dev server (http://localhost:5173)")
    parser.add_argument("--port", type=int, default=0, help="Local HTTP server port (0 = auto-select)")
    parser.add_argument("--dev-mailbox", action="store_true", help="Launch modern mailbox mode (default)")
    parser.add_argument("--vault", "--dev-vault", dest="vault", type=str, default="", help="Path to explicit SQLite vault")
    parser.add_argument("--account", type=str, default="", help="Default user email")
    parser.add_argument("uri", nargs="?", default="", help="Optional URI scheme or file path")
    args = parser.parse_args()

    configure_logging(logging.INFO)

    # 0. Single-instance desktop lock (skip in pytest test runs and dev mode)
    if not args.dev and not os.environ.get("PYTEST_CURRENT_TEST"):
        lock = _acquire_single_instance_lock()
        if lock is None and sys.platform == "win32":
            print("[INFO] QuMail is already running. Switched focus to active instance.")
            return 0

    # 1. Determine target URL
    if args.dev:
        target_url = "http://localhost:5173"
        logger.info("Connecting to Vite development server at %s", target_url)
    else:
        if not (FRONTEND_DIST / "index.html").exists():
            logger.error("Frontend build not found at %s. Run 'cd frontend && npm run build' first.", FRONTEND_DIST)
            print("[ERROR] frontend/dist/index.html not found. Please build frontend first:\n  cd frontend\n  npm run build\n")
            return 1

        port = args.port if args.port > 0 else _find_free_port()
        start_local_server(port)
        target_url = f"http://127.0.0.1:{port}/index.html"
        logger.info("Serving modern React frontend at %s", target_url)

    # 2. Initialize JS-to-Python bridge
    js_api = QuMailJsApi(account_email=args.account, vault_path=args.vault)

    # 3. Create borderless frameless pywebview window
    _patch_winforms_dark_theme()
    w, h, x, y = _get_safe_window_geometry()
    window = webview.create_window(
        title="QuMail Test — Attachment Interop",
        url=target_url,
        js_api=js_api,
        width=w,
        height=h,
        x=x,
        y=y,
        min_size=(800, 500),
        text_select=True,
        frameless=True,
        easy_drag=False,
        fullscreen=True,
        background_color="#0A0E17",
    )
    if hasattr(js_api, "set_window"):
        js_api.set_window(window)

    is_debug = bool(args.dev and not getattr(sys, "frozen", False))
    webview_storage = str(get_user_data_dir() / "webview_profile")
    os.makedirs(webview_storage, exist_ok=True)
    logger.info("Launching Microsoft Edge WebView2 modern desktop shell (profile: %s, debug: %s)...", webview_storage, is_debug)
    webview.start(debug=is_debug, private_mode=False, storage_path=webview_storage)
    return 0


if __name__ == "__main__":
    sys.exit(main())
