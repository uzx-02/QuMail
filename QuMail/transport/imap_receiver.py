# transport/imap_receiver.py — Authenticated IMAP email retrieval.
# Single responsibility: authenticate with Gmail or Yahoo IMAP and fetch incoming
# messages from the inbox. Returns structured InboxMessage objects containing the
# raw MIME message for mime/decapsulator.py to parse downstream.
# Provider is detected from the account's email domain.
# OAuth2 token acquisition is delegated to oauth2_gmail.py or oauth2_yahoo.py.
# Do not import from crypto/, mime/, portal/, certificates/, kme/, or smtp_sender.py.

import base64
import logging
import re
import email
import email.header
import email.utils
import imaplib
import ssl
from dataclasses import dataclass
from email.message import Message
from typing import Optional

logger = logging.getLogger(__name__)

from core.config import APP_NAME
from transport.oauth2_gmail import get_access_token as get_gmail_token, GmailAuthError
from transport.oauth2_yahoo import get_access_token as get_yahoo_token, YahooAuthError

class IMAPReceiverError(Exception):
    """Raised when the IMAP receive operation fails for any reason."""
    pass

class UnknownProviderError(IMAPReceiverError):
    """Raised when the account domain does not match any supported provider."""
    pass


# -------------------------------------------------------------------------
# Constants
# -------------------------------------------------------------------------

_IMAP_PORT:        int = 993       # Implicit TLS — standard for IMAP4
_IMAP_TIMEOUT_SEC: int = 15        # Seconds before IMAP connection is considered hung
_INBOX_FOLDER:     str = "INBOX"   # Default folder — not configurable in v1

_GMAIL_IMAP_HOST: str = "imap.gmail.com"
_YAHOO_IMAP_HOST: str = "imap.mail.yahoo.com"

# Domain sets used for provider detection from account email address.
# Intentionally mirrored from smtp_sender.py — not imported to avoid lateral dependency.
_GMAIL_DOMAINS: frozenset[str] = frozenset({"gmail.com", "googlemail.com"})
_YAHOO_DOMAINS: frozenset[str] = frozenset({
    "yahoo.com", "yahoo.co.uk", "yahoo.co.in", "yahoo.com.au",
    "yahoo.ca",  "yahoo.de",    "yahoo.fr",    "yahoo.es",
    "ymail.com", "rocketmail.com",
})


# -------------------------------------------------------------------------
# Custom Exceptions
# -------------------------------------------------------------------------

class IMAPReceiverError(Exception):
    """Raised when an IMAP fetch operation fails for any reason."""
    pass


class UnknownProviderError(IMAPReceiverError):
    """
    Raised when the account's email domain does not match any supported provider.
    Callers should surface this to the user via settings_window.py — it indicates
    an unsupported account type, not a transient network failure.
    """
    pass


class MessageNotFoundError(IMAPReceiverError):
    """
    Raised by fetch_message() when the requested UID does not exist in INBOX.
    Distinct from IMAPReceiverError so inbox_view.py can handle a missing message
    gracefully (e.g. deleted on server) without treating it as a connection failure.
    """
    pass


# -------------------------------------------------------------------------
# Result model
# -------------------------------------------------------------------------

@dataclass
class InboxMessage:
    """
    A fetched email message, structured for consumption by inbox_view.py.

    uid     : IMAP UID string — stable identifier for this message on the server.
    subject : Decoded Subject header, or empty string if absent.
    sender  : From header value as a plain string.
    date    : Date header value as a plain string.
    message : Parsed email.message.Message object — passed to mime/decapsulator.py
              to extract ciphertext and metadata for decryption.
    starred : True if IMAP \\Flagged flag is set on the server.
    seen    : True if IMAP \\Seen flag is set on the server.
    folder  : Local mailbox folder identity ('inbox', 'spam', 'trash', etc.).
    """
    uid:     str
    subject: str
    sender:  str
    date:    str
    message: Message
    starred: bool = False
    seen:    bool = True
    folder:  str = "inbox"
    sync_key: Optional[tuple] = None
    cached_row: Optional[dict] = None


# -------------------------------------------------------------------------
# Internal helpers
# -------------------------------------------------------------------------

def _detect_provider(account_email: str) -> str:
    """
    Derive the email provider from the account's email domain.

    Returns "gmail" or "yahoo".
    Raises UnknownProviderError if the domain is not in a known provider set.
    """
    try:
        domain = account_email.split("@")[1].lower()
    except IndexError:
        raise UnknownProviderError(
            f"Malformed account email address: '{account_email}'. "
            "Expected format: user@domain.tld"
        )

    if domain in _GMAIL_DOMAINS:
        return "gmail"
    if domain in _YAHOO_DOMAINS:
        return "yahoo"

    raise UnknownProviderError(
        f"Email domain '{domain}' is not a supported {APP_NAME} provider. "
        "Supported providers: Gmail, Yahoo."
    )


def _build_xoauth2_string(account_email: str, access_token: str) -> str:
    """
    Build the XOAUTH2 authentication payload as a base64-encoded bytes object.

    Format per the IMAP XOAUTH2 spec:
        "user={email}\\x01auth=Bearer {token}\\x01\\x01"

    imaplib's authenticate() callback must return bytes — the result is
    returned as bytes rather than str to match imaplib's expected signature.
    """
    raw = f"user={account_email}\x01auth=Bearer {access_token}\x01\x01"
    return base64.b64encode(raw.encode())


def _get_imap_credentials(provider: str, account_email: str) -> tuple[str, str]:
    """
    Obtain the IMAP host and a valid access token for the detected provider.

    Returns (imap_host, access_token).
    Raises IMAPReceiverError wrapping any auth-layer exception.
    """
    try:
        if provider == "gmail":
            return _GMAIL_IMAP_HOST, get_gmail_token(account_email, interactive=False)
        else:
            return _YAHOO_IMAP_HOST, get_yahoo_token()
    except (GmailAuthError, YahooAuthError) as exc:
        raise IMAPReceiverError(
            f"OAuth2 token acquisition failed for '{account_email}': {exc}"
        ) from exc


def _open_imap_connection(imap_host: str, account_email: str, access_token: str) -> imaplib.IMAP4_SSL:
    """
    Open an authenticated IMAP4_SSL connection and return the ready client.

    Uses XOAUTH2 via imaplib's authenticate() — the callback returns the
    pre-built XOAUTH2 bytes, which imaplib base64-encodes again internally.
    To avoid double-encoding, the callback returns already-encoded bytes and
    imaplib is called with the raw mechanism string.

    Raises IMAPReceiverError on connection or authentication failure.
    """
    xoauth2_bytes = _build_xoauth2_string(account_email, access_token)

    try:
        ssl_ctx = ssl.create_default_context()
        imap = imaplib.IMAP4_SSL(
            imap_host,
            _IMAP_PORT,
            ssl_context=ssl_ctx,
            timeout=_IMAP_TIMEOUT_SEC,
        )
        # Enforce timeout on the underlying SSL socket for every subsequent read/write.
        # Without this, the timeout only applies to the initial TCP connection.
        try:
            imap.socket().settimeout(_IMAP_TIMEOUT_SEC)
        except Exception:  # noqa: BLE001
            pass
        # imaplib.authenticate() base64-encodes the return value of the callback.
        # Since _build_xoauth2_string() already returns base64 bytes, the callback
        # decodes back to the original raw string so imaplib re-encodes correctly.
        imap.authenticate("XOAUTH2", lambda _: base64.b64decode(xoauth2_bytes))
        return imap
    except imaplib.IMAP4.error as exc:
        raise IMAPReceiverError(
            f"IMAP authentication failed for '{account_email}' "
            f"on '{imap_host}': {exc}"
        ) from exc
    except OSError as exc:
        raise IMAPReceiverError(
            f"Network error connecting to '{imap_host}:{_IMAP_PORT}': {exc}"
        ) from exc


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


def _parse_raw_message(uid: str, raw_bytes: bytes, starred: bool = False, seen: bool = True, folder: str = "inbox") -> InboxMessage:
    """
    Parse raw RFC 822 message bytes into an InboxMessage dataclass.

    Decodes both the Subject and From headers using email.header.decode_header
    to handle encoded-word syntax (e.g. =?UTF-8?B?...?= or =?UTF-8?Q?...?=) correctly.
    """
    msg = email.message_from_bytes(raw_bytes)

    # Decode encoded-word Subject if present — plain ASCII subjects pass through unchanged
    raw_subject = msg.get("Subject", "")
    subject_parts = email.header.decode_header(raw_subject)
    subject = "".join(
        part.decode(enc or "utf-8", errors="ignore") if isinstance(part, bytes) else str(part)
        for part, enc in subject_parts
    )

    # Decode encoded-word Sender / From header
    raw_from = msg.get("From", "")
    clean_name, email_addr = parse_rfc2047_sender(raw_from)
    sender_str = f'"{clean_name}" <{email_addr}>' if email_addr and clean_name else (clean_name or raw_from)

    return InboxMessage(
        uid=     uid,
        subject= subject,
        sender=  sender_str,
        date=    msg.get("Date", ""),
        message= msg,
        starred= starred,
        seen=    seen,
        folder=  folder,
    )


def _connect_imap(account_email: str) -> imaplib.IMAP4_SSL:
    """
    Establish an authenticated IMAP4_SSL connection for either custom IMAP or XOAUTH2.
    """
    from transport.custom_mailbox import load_custom_account
    custom = load_custom_account(account_email)
    ssl_ctx = ssl.create_default_context()

    if custom:
        imap_host = custom.get("imapHost") or "imap.gmail.com"
        imap_port = custom.get("imapPort") or 993
        password = custom.get("password", "")
        try:
            imap = imaplib.IMAP4_SSL(
                imap_host,
                int(imap_port),
                ssl_context=ssl_ctx,
                timeout=_IMAP_TIMEOUT_SEC,
            )
            imap.login(account_email, password)
            return imap
        except Exception as exc:
            raise IMAPReceiverError(f"Custom IMAP login failed for '{account_email}' on '{imap_host}': {exc}") from exc
    else:
        provider = _detect_provider(account_email)
        imap_host, access_token = _get_imap_credentials(provider, account_email)
        xoauth2_bytes = _build_xoauth2_string(account_email, access_token)
        try:
            imap = imaplib.IMAP4_SSL(
                imap_host,
                _IMAP_PORT,
                ssl_context=ssl_ctx,
                timeout=_IMAP_TIMEOUT_SEC,
            )
            try:
                imap.socket().settimeout(_IMAP_TIMEOUT_SEC)
            except Exception:
                pass
            imap.authenticate("XOAUTH2", lambda _: base64.b64decode(xoauth2_bytes))
            return imap
        except (GmailAuthError, YahooAuthError) as auth_err:
            raise IMAPReceiverError(f"OAuth authentication failed for '{account_email}': {auth_err}") from auth_err
        except Exception as exc:
            raise IMAPReceiverError(f"IMAP connection failed for '{account_email}' on '{imap_host}': {exc}") from exc


def _find_folder(imap: imaplib.IMAP4_SSL, folder_type: str, listing=None) -> Optional[str]:
    """
    Discover the mailbox folder name for 'spam', 'starred', or 'sent' on the IMAP server.
    """
    candidates = []
    if folder_type == "spam":
        candidates = ['"[Gmail]/Spam"', '"[Google Mail]/Spam"', 'Junk', 'Spam', '"Junk Email"', '"Bulk Mail"']
    elif folder_type == "starred":
        candidates = ['"[Gmail]/Starred"', '"[Google Mail]/Starred"', 'Starred']
    elif folder_type == "sent":
        candidates = ['"[Gmail]/Sent Mail"', '"[Google Mail]/Sent Mail"', '"Sent Mail"', 'Sent', '"Sent Messages"', '"Sent Items"']

    try:
        status, folder_lines = listing if listing is not None else imap.list()
        if status == "OK" and folder_lines:
            for raw_line in folder_lines:
                if not raw_line:
                    continue
                line_str = raw_line.decode(errors="ignore") if isinstance(raw_line, bytes) else str(raw_line)
                lower_line = line_str.lower()
                if folder_type == "spam" and ("\\junk" in lower_line or "\\spam" in lower_line):
                    parts = line_str.rsplit('"', 2)
                    if len(parts) >= 2:
                        return f'"{parts[1]}"'
                    return line_str.split()[-1]
                elif folder_type == "starred" and ("\\flagged" in lower_line or "\\starred" in lower_line):
                    parts = line_str.rsplit('"', 2)
                    if len(parts) >= 2:
                        return f'"{parts[1]}"'
                    return line_str.split()[-1]
                elif folder_type == "sent" and ("\\sent" in lower_line or "sent mail" in lower_line or "sent items" in lower_line):
                    parts = line_str.rsplit('"', 2)
                    if len(parts) >= 2:
                        return f'"{parts[1]}"'
                    return line_str.split()[-1]
    except Exception:
        pass

    for cand in candidates:
        try:
            status, _ = imap.select(cand, readonly=True)
            if status == "OK":
                return cand
        except Exception:
            continue
    return None


# -------------------------------------------------------------------------
# Public interface
# -------------------------------------------------------------------------

def _private_folder(account, folder, limit):
    with _connect_imap(account) as imap:
        mailbox = _INBOX_FOLDER if folder == "inbox" else _find_folder(imap, folder)
        fallback = not mailbox and folder == "starred"
        if fallback:
            mailbox = _INBOX_FOLDER
        if not mailbox or imap.select(mailbox, readonly=True)[0] != "OK":
            return []
        return _sync_selected(imap, account, mailbox, "inbox" if fallback else folder,
                              limit, {}, flagged=fallback)


def fetch_inbox(account_email: str, max_count: int = 50):
    return _private_folder(account_email, "inbox", max_count)


def fetch_spam(account_email: str, max_count: int = 50):
    return _private_folder(account_email, "spam", max_count)


def fetch_starred(account_email: str, max_count: int = 50):
    return _private_folder(account_email, "starred", max_count)


def fetch_sent(account_email: str, max_count: int = 50):
    return _private_folder(account_email, "sent", max_count)


def protected_candidate(headers):
    """Routing only. These headers cannot authenticate a sender."""
    if len(headers.get_all("Content-Type", [])) != 1:
        return False
    mime = headers.get_content_type()
    if mime == "multipart/encrypted":
        # Original desktop text-only envelopes have no proprietary outer marker.
        return str(headers.get_param("protocol") or "").lower() == "application/pgp-encrypted"
    if mime == "multipart/mixed":
        return headers.get_all("X-QuMail-PQ-Payload") == ["hybrid-v1"]
    return (mime == "multipart/alternative"
            and headers.get_all("X-QuMail-Secure-Link") == ["weblink-v1"])


def _eligible(imap, ids):
    if not ids:
        return set()
    query = "(UID BODY.PEEK[HEADER.FIELDS (CONTENT-TYPE X-QUMAIL-PQ-PAYLOAD X-QUMAIL-SECURE-LINK)])"
    status, parts = imap.uid("FETCH", ",".join(ids), query)
    if status != "OK":
        raise RuntimeError("IMAP metadata unavailable")
    seen, selected = set(), set()
    for part in parts or []:
        if not isinstance(part, tuple) or not isinstance(part[1], bytes):
            continue
        match = re.search(rb"\bUID\s+(\d+)", part[0], re.I)
        if not match:
            continue
        uid = match[1].decode()
        if uid not in ids or uid in seen:
            raise RuntimeError("Unexpected IMAP metadata")
        seen.add(uid)
        if protected_candidate(email.message_from_bytes(part[1])):
            selected.add(uid)
    if seen != set(ids):
        raise RuntimeError("Incomplete IMAP metadata")
    return selected


def _sync_selected(imap, account, mailbox, folder, limit, cache, *, flagged=False, skipped=None):
    """Use a selected mailbox's UID epoch. Never trust UIDs across mailbox resets."""
    status, data = imap.uid("SEARCH", None, "FLAGGED" if flagged else "ALL")
    if status != "OK" or not data or data[0] is None:
        raise RuntimeError("IMAP search incomplete")
    ids = data[0].decode("ascii").split()[-limit:][::-1]
    if not ids:
        return []
    response = imap.response("UIDVALIDITY")[1]
    epoch = response[0] if response else None
    reusable = bool(epoch and epoch.isdigit() and int(epoch) > 0)
    keys = {uid: (account, mailbox, epoch, uid) if reusable else None for uid in ids}
    hits = {uid: cache[key] for uid, key in keys.items() if key and key in cache}
    # UIDs are immutable only for a given account, mailbox and UIDVALIDITY.
    # Remember excluded IDs, never their headers or message data.
    if skipped is None:
        skipped = set()
    unknown = [uid for uid in ids if uid not in hits and keys[uid] not in skipped]
    candidates = _eligible(imap, unknown)
    skipped.update(keys[uid] for uid in unknown if keys[uid] and uid not in candidates)
    ids = [uid for uid in ids if uid in hits or uid in candidates]
    rows = {}
    for group, query in ((list(hits), "(UID FLAGS)"),
                         ([uid for uid in ids if uid not in hits], "(UID FLAGS BODY.PEEK[])")):
        if not group:
            continue
        status, data = imap.uid("FETCH", ",".join(group), query)
        if status != "OK":
            raise RuntimeError("IMAP fetch incomplete")
        for part in data or []:
            header = part[0] if isinstance(part, tuple) else part
            if not isinstance(header, bytes):
                continue
            uid_match = re.search(rb"\bUID\s+(\d+)", header, re.I)
            flags = re.search(rb"FLAGS\s*\(([^)]*)\)", header, re.I)
            if not uid_match or not flags:
                continue
            uid = uid_match[1].decode()
            if uid not in group:
                continue
            values = flags[1].lower().split()
            star = flagged or folder == "starred" or b"\\flagged" in values
            seen = b"\\seen" in values
            if uid in hits:
                item = InboxMessage(uid, "", "", "", Message(), star, seen, folder,
                                    cached_row=hits[uid])
            elif isinstance(part, tuple):
                item = _parse_raw_message(uid, part[1], starred=star, seen=seen, folder=folder)
                if not protected_candidate(item.message):
                    raise RuntimeError("Changed IMAP message type")
            else:
                continue
            item.sync_key = keys[uid]
            rows[uid] = item
    if len(rows) != len(ids):
        raise RuntimeError("Incomplete IMAP snapshot; retry sync")
    return [rows[uid] for uid in ids]


def fetch_all_folders(account_email: str, max_inbox: int = 50, max_sent: int = 30,
                      max_spam: int = 20, max_starred: int = 20, *, cache=None, skipped=None):
    """Refresh membership and flags every time, fetching only uncached bodies."""
    results = {}
    with _connect_imap(account_email) as imap:
        listing = imap.list()
        for folder, limit in (("inbox", max_inbox), ("sent", max_sent),
                              ("spam", max_spam), ("starred", max_starred)):
            mailbox = _INBOX_FOLDER if folder == "inbox" else _find_folder(imap, folder, listing)
            fallback = not mailbox and folder == "starred"
            if fallback:
                mailbox = _INBOX_FOLDER
            if not mailbox:
                results[folder] = []
                continue
            if imap.select(mailbox, readonly=True)[0] != "OK":
                raise RuntimeError("IMAP select failed")
            results[folder] = _sync_selected(
                imap, account_email, mailbox, "inbox" if fallback else folder,
                limit, cache or {}, flagged=fallback, skipped=skipped)
    return results


def move_message(account_email: str, uid: str, from_folder: str = "INBOX", to_folder: str = "SPAM") -> bool:
    """
    Move a message between folders on the IMAP server (e.g. INBOX <-> SPAM).
    """
    if not uid or not account_email:
        return False
    try:
        imap = _connect_imap(account_email)
        with imap:
            src = _find_folder(imap, "spam") if from_folder.upper() == "SPAM" else _INBOX_FOLDER
            dst = _find_folder(imap, "spam") if to_folder.upper() == "SPAM" else _INBOX_FOLDER

            if not src or not dst:
                return False

            status, _ = imap.select(src, readonly=False)
            if status != "OK":
                return False

            # Try UID MOVE (RFC 6855)
            try:
                status, _ = imap.uid("MOVE", uid, dst)
                if status == "OK":
                    return True
            except Exception:
                pass

            # Fallback to COPY + STORE \Deleted + EXPUNGE
            status, _ = imap.uid("COPY", uid, dst)
            if status == "OK":
                imap.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                imap.expunge()
                return True
            return False
    except Exception as exc:
        logger.debug("IMAP move_message error for %s uid %s: %s", account_email, uid, exc)
        return False


def fetch_message(account_email: str, uid: str) -> InboxMessage:
    """
    Fetch a single message from INBOX by its IMAP UID.
    """
    imap = _connect_imap(account_email)

    try:
        with imap:
            imap.select(_INBOX_FOLDER, readonly=True)

            if not uid.isdecimal() or uid not in _eligible(imap, [uid]):
                raise MessageNotFoundError("Outside the protected mailbox")
            status, msg_data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK" or not msg_data or msg_data[0] is None:
                raise MessageNotFoundError(
                    f"No message with UID '{uid}' found in INBOX for '{account_email}'. "
                    "It may have been deleted on the server."
                )

            raw_bytes = msg_data[0][1]
            return _parse_raw_message(uid, raw_bytes)

    except (IMAPReceiverError, MessageNotFoundError):
        raise
    except imaplib.IMAP4.error as exc:
        raise IMAPReceiverError(f"IMAP error fetching UID '{uid}': {exc}") from exc


def set_message_flags(
    account_email: str,
    uid: str,
    add_flags: list[str] | None = None,
    remove_flags: list[str] | None = None,
    folder: str = "INBOX",
) -> bool:
    """
    Synchronize IMAP flags (such as \\Flagged and \\Seen) for a single UID.
    Returns True on success, False if connection or STORE fails.
    """
    if not uid or (not add_flags and not remove_flags):
        return False

    try:
        imap = _connect_imap(account_email)
        with imap:
            target_folder = _INBOX_FOLDER
            if folder.lower() in ("spam", "sent", "starred"):
                target_folder = _find_folder(imap, folder.lower())
                if not target_folder:
                    return False
            elif folder.upper() != "INBOX":
                target_folder = folder

            if imap.select(target_folder, readonly=False)[0] != "OK":
                return False
            if add_flags:
                flag_arg = "(" + " ".join(add_flags) + ")"
                imap.uid("STORE", uid, "+FLAGS.SILENT", flag_arg)
            if remove_flags:
                flag_arg = "(" + " ".join(remove_flags) + ")"
                imap.uid("STORE", uid, "-FLAGS.SILENT", flag_arg)
        return True
    except Exception:
        return False
