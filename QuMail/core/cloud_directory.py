"""
Cloud Directory and WebLink gateway client.

Implements:
1. Exact email normalization matching Cloudflare Worker specification.
2. Authenticated POST-body public key directory lookups.
3. Multi-device registration with ML-DSA-65 Proof of Possession.
4. Sender-side full device-set pinning (TOFU) with change and addition warnings.
5. Ephemeral WebLink dispatch with client-side key derivation and server-gated passcode.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from core.config import get_directory_server_url, get_user_data_dir
from core.logging_config import get_logger

logger = get_logger("cloud_directory")


def _validated_https_url(url: str) -> str:
    """Accept a direct HTTPS endpoint only; reject SSRF-prone URL forms."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Directory endpoint must be an absolute HTTPS URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Directory endpoint must not include credentials.")
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not silently follow a redirect to an unchecked authority."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def normalize_email(raw_email: str) -> str:
    """
    Normalize email according to domain-specific privacy and anti-aliasing rules.
    1. For gmail.com and googlemail.com: strip dots, strip +tags, normalize domain to gmail.com.
    2. For all other domains: lowercase and trim whitespace only (preserve dots and +tags).
    """
    cleaned = raw_email.strip().lower()
    if "@" not in cleaned:
        return cleaned

    local_part, domain = cleaned.split("@", 1)

    if domain == "googlemail.com":
        domain = "gmail.com"

    if domain == "gmail.com":
        no_plus = local_part.split("+")[0]
        no_dots = no_plus.replace(".", "")
        return f"{no_dots}@{domain}"

    return f"{local_part}@{domain}"


class KeyMismatchWarning(Exception):
    """Raised when an existing contact's pinned device key changes unexpectedly."""


class DeviceAddedNotice(Exception):
    """Raised when an existing contact enrolls an additional device."""


class DirectoryAuthRequired(RuntimeError):
    """An account-scoped directory session must be re-established by the UI."""


class DirectoryProofUnavailable(RuntimeError):
    """The local provider cannot yet create the required ML-DSA PoP signature."""


@dataclass(frozen=True)
class DirectoryAccountContext:
    """Immutable owner for a directory operation.

    OAuth credentials remain in the local account-specific credential store.  The
    directory receives only the opaque QuMail identity and a short-lived opaque
    directory session; it never receives a refresh token or uses a process-wide
    default Google credential.
    """

    email: str
    issuer: str
    subject: str
    qumail_identity_id: str
    device_id: str

    def __post_init__(self) -> None:
        if (not self.email.strip() or "@" not in self.email or
                self.issuer != "https://accounts.google.com" or
                not self.subject or not self.qumail_identity_id or not self.device_id):
            raise ValueError("Directory operations require a verified account context.")


class ContactPinningStore:
    """
    Persistent store for contact device-set pinning (TOFU) in the local vault.
    Guards against rogue key injection by recording all active device fingerprints per recipient.
    """

    def __init__(self, data_dir: Optional[str] = None):
        self.store_path = (get_user_data_dir() if data_dir is None else get_user_data_dir()) / "contact_pins.json"
        self._pins: Dict[str, Dict[str, Any]] = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        try:
            if self.store_path.is_file():
                with open(self.store_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, ValueError) as exc:
            raise KeyMismatchWarning("Cannot verify contact pins. Check the local pin store.") from exc
        return {}

    def _save(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.store_path, "w", encoding="utf-8") as f:
                json.dump(self._pins, f, indent=2)
        except Exception as exc:
            logger.debug("Could not persist contact pins: %s", exc)

    def has_pin(self, email: str) -> bool:
        return email.strip().lower() in self._load()

    def check_and_update_device_set(
        self,
        normalized_email: str,
        incoming_devices: List[Dict[str, Any]],
        *, confirm_change: Optional[Callable[[str], bool]] = None,
    ) -> Tuple[bool, str]:
        """
        Check incoming device set against local pinned device set.
        Returns (is_verified, warning_message).
        """
        if not incoming_devices:
            return False, "No active device certificates registered."

        incoming_fps = {d["fingerprint"] for d in incoming_devices}
        # Another lookup may have pinned this recipient since the client was created.
        self._pins = self._load()
        stored = self._pins.get(normalized_email)

        # 1. First interaction: Pin complete device set (Trust On First Use)
        if not stored:
            self._pins[normalized_email] = {
                "pinned_at": int(time.time()),
                "fingerprints": sorted(list(incoming_fps)),
                "devices": incoming_devices,
            }
            self._save()
            logger.info("Pinned %d initial device(s) for contact %s (TOFU)", len(incoming_fps), normalized_email)
            return True, ""

        pinned_fps = set(stored.get("fingerprints", []))

        # 2. Exact match: All keys identical
        # The wire fingerprint covers the signing key. Also bind the actual
        # certificate used to encrypt and verify, even if that label is reused.
        def device_keys(device):
            return device["fingerprint"], device.get("public_key_bundle")

        pinned_devices = {d["device_id"]: device_keys(d) for d in stored["devices"]}
        unchanged = all(d["device_id"] not in pinned_devices or
                        pinned_devices[d["device_id"]] == device_keys(d) for d in incoming_devices)
        ids = {d["device_id"] for d in incoming_devices}
        if unchanged and ids == pinned_devices.keys() and incoming_fps == pinned_fps:
            return True, ""

        added = ids - pinned_devices.keys()
        expansion = unchanged and added and pinned_devices.keys() <= ids
        warning = (
            f"SECURITY WARNING: key changed for {normalized_email}. Potential Man-In-The-Middle attack.\n"
            f"Previous fingerprints: {sorted(pinned_fps)}\nNew fingerprints: {sorted(incoming_fps)}\n"
            "Have you independently verified the new keys and want to replace the pinned keys?"
        )
        if expansion:
            warning = (
                f"Security Notice: {normalized_email} has added {len(added)} new device(s).\n"
                f"New devices: {sorted((d['device_id'], d['fingerprint']) for d in incoming_devices if d['device_id'] in added)}\n"
                "Have you independently verified these devices and want to trust them?"
            )
        if confirm_change is None or confirm_change(warning) is not True:
            return False, warning
        # A confirmation dialog can stay open while another lookup updates the file.
        latest = self._load()
        if latest.get(normalized_email) != stored:
            return False, warning
        self._pins = latest
        self._pins[normalized_email].update(
            fingerprints=sorted(incoming_fps), devices=incoming_devices, last_updated=int(time.time())
        )
        self._save()
        return True, warning if expansion else ""


class CloudDirectoryClient:
    """
    Client for interacting with the QuMail 24/7 Cloudflare Public Key Directory & WebLink Gateway.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        session_token: Optional[str] = None,
        http_timeout: float = 8.0,
        account: Optional[DirectoryAccountContext] = None,
    ):
        self.base_url = (base_url or get_directory_server_url()).rstrip("/")
        self.account = account
        # A caller may inject a short-lived token (for tests or an already-owned
        # request), but this class no longer reads environment/default OAuth
        # credentials.  Persistent sessions are loaded only for ``account``.
        self.session_token = session_token or ""
        if not self.session_token and self.account:
            self._load_account_session()
        self.timeout = http_timeout
        self.pinning_store = ContactPinningStore()

    def _load_account_session(self) -> None:
        if not self.account:
            return
        try:
            from transport.oauth2_gmail import _load_credentials
            _, token_meta = _load_credentials(self.account.email)
            if not token_meta:
                return
            if ((token_meta.get("email") or "").strip().lower() != self.account.email.strip().lower() or
                    token_meta.get("issuer") != self.account.issuer or
                    token_meta.get("subject") != self.account.subject):
                logger.warning("Ignored directory session whose credential owner did not match the account context.")
                return
            if token_meta.get("directory_origin") == self.base_url:
                self.session_token = token_meta.get("directory_session_token") or ""
        except Exception as exc:
            logger.debug("Could not load account-scoped directory session: %s", type(exc).__name__)

    def _save_account_session(self, session_token: str) -> None:
        if not self.account:
            raise DirectoryAuthRequired("Directory session has no verified account owner.")
        from transport.oauth2_gmail import _load_credentials, _save_credentials
        creds, token_meta = _load_credentials(self.account.email)
        if not creds or not token_meta:
            raise DirectoryAuthRequired("Google credentials for this account are unavailable.")
        if ((token_meta.get("email") or "").strip().lower() != self.account.email.strip().lower() or
                token_meta.get("issuer") != self.account.issuer or
                token_meta.get("subject") != self.account.subject):
            raise DirectoryAuthRequired("Google credential ownership changed; reconnect this account.")
        token_meta["directory_origin"] = self.base_url
        token_meta["directory_session_token"] = session_token
        _save_credentials(creds, token_meta, email=self.account.email)

    def _ensure_session_token(self) -> None:
        """Reload only an owned opaque directory session; never refresh Google here."""
        if self.session_token:
            return
        self._load_account_session()

    def _post(self, path: str, payload: Dict[str, Any], require_auth: bool = False) -> Dict[str, Any]:
        if not self.base_url:
            raise ValueError("Ask the person who set up your group for the directory address.")
        url = _validated_https_url(f"{self.base_url}{path}")
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "QuMail-Desktop/1.0",
        }
        if require_auth and not self.session_token:
            self._ensure_session_token()
        if require_auth and not self.session_token:
            raise DirectoryAuthRequired("Directory authentication is required. Reconnect this account to continue.")
        if require_auth and self.session_token:
            headers["Authorization"] = f"Bearer {self.session_token}"

        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            import ssl
            ctx = ssl.create_default_context()
            try:
                opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ctx))
                resp_cm = opener.open(req, timeout=self.timeout)
            except TypeError:
                resp_cm = urllib.request.urlopen(req, timeout=self.timeout)

            with resp_cm as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
        except urllib.error.HTTPError as err:
            if err.code == 401 and require_auth:
                logger.info("Directory session token rejected (401); interactive reconnection is required.")
                self.session_token = ""
                raise DirectoryAuthRequired("Directory session expired. Reconnect this account to continue.") from err

            err_body = err.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(err_body)
                msg = parsed.get("error", err_body)
            except Exception:
                msg = err_body
            raise RuntimeError(f"Directory request failed ({err.code}): {msg}") from err
        except Exception as exc:
            raise RuntimeError(f"Could not connect to QuMail Directory: {exc}") from exc

    def _put_bytes(self, path: str, payload: bytes, require_auth: bool = False) -> None:
        """Upload already-encrypted binary data without JSON or base64 expansion."""
        if not self.base_url:
            raise ValueError("Ask the person who set up your group for the directory address.")
        url = _validated_https_url(f"{self.base_url}{path}")
        headers = {
            "Content-Type": "application/octet-stream",
            "User-Agent": "QuMail-Desktop/1.0",
        }
        if require_auth and not self.session_token:
            self._ensure_session_token()
        if require_auth and not self.session_token:
            raise DirectoryAuthRequired("Directory authentication is required. Reconnect this account to continue.")
        if require_auth:
            headers["Authorization"] = f"Bearer {self.session_token}"

        req = urllib.request.Request(url, data=payload, headers=headers, method="PUT")
        try:
            import ssl
            ctx = ssl.create_default_context()
            try:
                opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ctx))
                response_cm = opener.open(req, timeout=self.timeout)
            except TypeError:
                response_cm = urllib.request.urlopen(req, timeout=self.timeout)
            with response_cm:
                return
        except urllib.error.HTTPError as err:
            if err.code == 401 and require_auth:
                self.session_token = ""
                raise DirectoryAuthRequired("Directory session expired. Reconnect this account to continue.") from err
            err_body = err.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(err_body).get("error", err_body)
            except Exception:
                message = err_body
            raise RuntimeError(f"Directory attachment upload failed ({err.code}): {message}") from err
        except Exception as exc:
            raise RuntimeError(f"Could not upload encrypted WebLink attachment: {exc}") from exc

    def get_challenge(self) -> str:
        """Fetch fresh Proof-of-Possession challenge nonce."""
        res = self._post("/api/v1/auth/challenge", {})
        return res.get("nonce_hex", "")

    def register_google(
        self,
        id_token: str,
        device_id: str,
        device_label: str,
        kem_public_bytes: bytes,
        dsa_public_bytes: bytes,
        pop_signature_bytes: bytes | str,
        server_nonce: str,
        raw_public_bytes: Optional[bytes] = None,
        root_fingerprint: str = "",
        key_version: int = 1,
        lifecycle: str = "active",
    ) -> Dict[str, Any]:
        """Enroll device using Google OIDC ID token."""
        if not self.account:
            raise DirectoryAuthRequired("Directory enrollment requires an explicit verified account context.")
        if not id_token:
            raise DirectoryAuthRequired("A fresh verified Google ID token is required for directory enrollment.")
        cert_bundle = {
            "kem_public_base64": base64.b64encode(kem_public_bytes).decode("ascii") if isinstance(kem_public_bytes, bytes) else str(kem_public_bytes),
            "dsa_public_base64": base64.b64encode(dsa_public_bytes).decode("ascii") if isinstance(dsa_public_bytes, bytes) else str(dsa_public_bytes),
        }
        if raw_public_bytes:
            cert_bundle["raw_public_base64"] = base64.b64encode(raw_public_bytes).decode("ascii")

        pop_sig_str = (
            base64.b64encode(pop_signature_bytes).decode("ascii")
            if isinstance(pop_signature_bytes, bytes)
            else str(pop_signature_bytes)
        )

        payload = {
            "id_token": id_token,
            "qumail_identity_id": self.account.qumail_identity_id,
            "device_id": device_id,
            "device_label": device_label,
            "public_key_bundle": cert_bundle,
            "pop_signature": pop_sig_str,
            "server_nonce": server_nonce,
            "key_metadata": {
                "root_fingerprint": root_fingerprint,
                "suite": "QUMAIL-OPENPGP-PQ-v1/ML-KEM-768+ML-DSA-65",
                "key_version": key_version,
                "lifecycle": lifecycle,
            },
        }
        res = self._post("/api/v1/auth/google", payload)
        if res.get("session_token"):
            self.session_token = res["session_token"]
            self._save_account_session(self.session_token)
        return res

    def send_custom_otp(self, email: str, turnstile_token: str = "") -> Dict[str, Any]:
        """Dispatch 6-digit OTP to custom mailbox via Cloudflare Worker & Resend."""
        return self._post("/api/v1/auth/custom/send-otp", {
            "email": email,
            "turnstile_token": turnstile_token,
        })

    def verify_custom_otp_and_enroll(
        self,
        email: str,
        challenge_id: str,
        otp: str,
        device_id: str,
        device_label: str,
        kem_public_bytes: bytes,
        dsa_public_bytes: bytes,
        pop_signature_bytes: bytes,
        server_nonce: str,
    ) -> Dict[str, Any]:
        """Verify OTP and enroll device."""
        payload = {
            "email": email,
            "challenge_id": challenge_id,
            "otp": otp,
            "qumail_identity_id": self.account.qumail_identity_id,
            "device_id": device_id,
            "device_label": device_label,
            "public_key_bundle": {
                "raw_public_base64": base64.b64encode(kem_public_bytes).decode("ascii"),
                "kem_public_base64": base64.b64encode(kem_public_bytes).decode("ascii"),
                "dsa_public_base64": base64.b64encode(dsa_public_bytes).decode("ascii"),
            },
            "pop_signature": base64.b64encode(pop_signature_bytes).decode("ascii"),
            "server_nonce": server_nonce,
        }
        res = self._post("/api/v1/auth/custom/verify-otp", payload)
        if res.get("session_token"):
            self.session_token = res["session_token"]
        return res

    def lookup(self, recipient_email: str, *,
               confirm_change: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
        """
        Query public key directory via authenticated POST body (metadata-minimized).
        Returns device certificates and evaluates client-side TOFU pinning.
        """
        norm_email = normalize_email(recipient_email)
        res = self._post("/api/v1/directory/lookup", {"email": norm_email}, require_auth=True)

        if not res.get("found") or not res.get("devices"):
            return {
                "found": False,
                "email": norm_email,
                "devices": [],
                "verified": False,
                "warning": "Recipient has not registered with QuMail.",
            }

        devices = res["devices"]
        is_ok, warning = self.pinning_store.check_and_update_device_set(
            norm_email, devices, confirm_change=confirm_change
        )

        return {
            "found": True,
            "email": norm_email,
            "devices": devices if is_ok else [],
            "verified": is_ok,
            "warning": warning,
        }

    def create_weblink(
        self,
        plaintext_body: str,
        sender_email: str,
        recipient_email: str,
        passcode: Optional[str] = None,
        require_email_otp: bool = True,
        max_views: int = 5,
        burn_after_read: bool = False,
        ttl_days: int = 7,
        attachments: Optional[List[Tuple[bytes, str]]] = None,
        ttl_hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate an Ephemeral WebLink.
        Encrypts payload client-side with AES-256-GCM.
        Generates secret URL fragment (#key=...) that is never transmitted to Cloudflare.
        By default, enables zero-friction Email OTP gating so only the intended recipient
        can reveal the message.  Set require_email_otp=False to disable (direct-reveal mode).
        """
        if not self.session_token:
            self._ensure_session_token()

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        raw_aes_key = secrets.token_bytes(32)
        iv = secrets.token_bytes(12)

        has_passcode = bool(passcode and passcode.strip())
        passcode_salt_hex = ""
        passcode_tag = ""

        # Derive encryption key if passcode is configured (Advanced Security mode)
        if has_passcode:
            salt_bytes = secrets.token_bytes(16)
            passcode_salt_hex = salt_bytes.hex()
            # K_encrypted = HMAC-SHA256(raw_key, passcode)
            enc_key = hmac_bytes(raw_aes_key, passcode.strip().encode("utf-8"))
            # Tag for server-side gate: SHA-256(passcode + salt)
            passcode_tag = hashlib.sha256(passcode.strip().encode("utf-8") + salt_bytes).hexdigest()
        else:
            enc_key = raw_aes_key

        # Encrypt payload. Attachments use the same effective key but distinct
        # AES-GCM nonces and opaque, bounded D1 chunks.
        aesgcm = AESGCM(enc_key)
        payload_bytes = plaintext_body.encode("utf-8")
        ciphertext = aesgcm.encrypt(iv, payload_bytes, None)

        # Zero-friction Email OTP gating: SHA-256(normalizedEmail + salt) stored server-side.
        # The plaintext recipient email is never stored in Cloudflare D1.
        # Normalization MUST match the Worker's normalizeEmail() logic exactly.
        recipient_email_hash: Optional[str] = None
        recipient_email_salt: Optional[str] = None
        if require_email_otp and recipient_email:
            norm_email = _normalize_email_like_worker(recipient_email)
            salt_bytes16 = secrets.token_bytes(16)
            recipient_email_salt = salt_bytes16.hex()
            recipient_email_hash = hashlib.sha256(
                (norm_email + recipient_email_salt).encode("utf-8")
            ).hexdigest()

        attachment_specs: List[Dict[str, Any]] = []
        attachment_data: List[Tuple[str, bytes]] = []
        total_attachment_bytes = 0
        chunk_size = 512 * 1024
        for data_bytes, filename in attachments or []:
            if not isinstance(data_bytes, bytes):
                raise ValueError("WebLink attachments must be binary data.")
            if not data_bytes:
                continue
            total_attachment_bytes += len(data_bytes)
            if total_attachment_bytes > 10 * 1024 * 1024:
                raise ValueError("Secure Web Link attachments exceed the 10 MiB total limit.")

            attachment_id = secrets.token_hex(16)
            filename_iv = secrets.token_bytes(12)
            encrypted_filename = aesgcm.encrypt(filename_iv, filename.encode("utf-8"), None)
            chunk_count = (len(data_bytes) + chunk_size - 1) // chunk_size
            attachment_specs.append({
                "attachment_id": attachment_id,
                "encrypted_filename": base64.b64encode(encrypted_filename).decode("ascii"),
                "filename_iv_b64": base64.b64encode(filename_iv).decode("ascii"),
                "plaintext_size": len(data_bytes),
                "chunk_count": chunk_count,
            })
            attachment_data.append((attachment_id, data_bytes))

        payload: Dict[str, Any] = {
            "encrypted_payload": base64.b64encode(ciphertext).decode("ascii"),
            "iv_hex": iv.hex(),
            "has_passcode": has_passcode,
            "passcode_tag": passcode_tag if has_passcode else None,
            "passcode_salt_hex": passcode_salt_hex if has_passcode else None,
            "max_views": max_views,
            "burn_after_read": burn_after_read,
            "ttl_days": ttl_days,
            "ttl_hours": ttl_hours,
            "recipient_email_hash": recipient_email_hash,
            "recipient_email_salt": recipient_email_salt,
            "attachments": attachment_specs,
        }

        res = self._post("/api/v1/weblinks/create", payload, require_auth=True)
        link_id = res.get("link_id", "")
        if not link_id:
            raise RuntimeError("Directory did not return a WebLink identifier.")
        for attachment_id, data_bytes in attachment_data:
            for index, offset in enumerate(range(0, len(data_bytes), chunk_size)):
                iv = secrets.token_bytes(12)
                aad = f"{link_id}:{attachment_id}:{index}".encode("utf-8")
                chunk = aesgcm.encrypt(iv, data_bytes[offset:offset + chunk_size], aad)
                self._put_bytes(
                    f"/api/v1/weblinks/{link_id}/attachments/{attachment_id}/chunks/{index}?iv={base64.urlsafe_b64encode(iv).decode('ascii')}",
                    chunk, require_auth=True,
                )
        access_url = res.get("access_url", f"{self.base_url}/v/{link_id}")

        # The decryption key is appended strictly to the URL fragment (#)
        # and is never transmitted to any server per RFC 3986 §3.5.
        full_url = f"{access_url}#key={raw_aes_key.hex()}"
        if attachment_data:
            full_url += "&chunk_aad=1"

        return {
            "link_id": link_id,
            "access_url": full_url,
            "has_passcode": has_passcode,
            "has_email_otp": require_email_otp and bool(recipient_email_hash),
            "expires_at": res.get("expires_at"),
            "burn_after_read": burn_after_read,
        }


def hmac_bytes(key: bytes, msg: bytes) -> bytes:
    import hmac
    return hmac.new(key, msg, hashlib.sha256).digest()


def _normalize_email_like_worker(raw_email: str) -> str:
    """
    Mirror the Cloudflare Worker's normalizeEmail() function exactly.
    Gmail: strip dots from local part and remove +tags, normalize googlemail.com -> gmail.com.
    Non-Gmail: lowercase only, preserve dots and +tags.
    """
    trimmed = raw_email.strip().lower()
    at_idx = trimmed.find("@")
    if at_idx == -1:
        return trimmed
    local = trimmed[:at_idx]
    domain = trimmed[at_idx + 1:]
    if domain == "googlemail.com":
        domain = "gmail.com"
    if domain == "gmail.com":
        no_plus = local.split("+")[0]
        no_dots = no_plus.replace(".", "")
        return f"{no_dots}@{domain}"
    return f"{local}@{domain}"
