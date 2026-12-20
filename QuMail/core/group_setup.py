"""Local desktop setup. Never log a submitted value or an invitation."""
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from core import config

INVALID = "This code looks incomplete or mistyped. Ask your admin to send it again."
BAD_SERVER = "Enter a secure group server address starting with https://, without a path."
UNREACHABLE = "We couldn’t reach your group server. Check your connection and the group server address."
MISSING = "Before you sign in, add your group's invitation code or setup file, or enter the Client ID and Client secret."


class SetupError(ValueError):
    """Only fixed, user-safe messages belong here."""


def server_origin(value):
    from core.cloud_directory import _validated_https_url

    if not isinstance(value, str) or len(value) > 300 or not re.fullmatch(
        r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/?", value, re.I
    ):
        raise SetupError(BAD_SERVER)
    try:
        parsed = urlsplit(_validated_https_url(value))
        port = parsed.port
        host = parsed.hostname or ""
    except ValueError:
        raise SetupError(BAD_SERVER) from None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # Only domain names are accepted. Reject numeric and local names too.
        pass
    else:
        raise SetupError(BAD_SERVER)
    labels = host.split(".")
    if (len(host) > 253 or len(labels) < 2 or not labels[-1].isalpha()
            or labels[-1] in {"localhost", "local", "internal"}
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels)
            or port == 0):
        raise SetupError(BAD_SERVER)
    return "https://" + host + (f":{port}" if port and port != 443 else "")


def health(value):
    """Check one resolved public endpoint with TLS hostname verification and no redirects."""
    origin = server_origin(value)
    parsed = urlsplit(origin)
    context = ssl.create_default_context()
    conn = http.client.HTTPSConnection(  # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected  # Public HTTPS origin check uses default TLS verification (CERT_REQUIRED + check_hostname) and no redirects.
        parsed.hostname, parsed.port or 443, timeout=8, context=context
    )
    try:
        addresses = socket.getaddrinfo(conn.host, conn.port, type=socket.SOCK_STREAM)
        for _, _, _, _, addr in addresses:
            ip = ipaddress.ip_address(addr[0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise SetupError(BAD_SERVER)
        # Pin the validated address for this connection, preserving SNI and Host.
        conn._create_connection = lambda *a, **kw: socket.create_connection(addresses[0][4][:2], 8)
        conn.request("GET", "/api/v1/health", headers={"Accept": "application/json"})
        response = conn.getresponse()
        body = response.read(8193)
        if response.status == 200 and len(body) <= 8192 and json.loads(body).get("status") == "healthy":
            return origin
    except SetupError:
        raise
    except (OSError, ValueError, AttributeError, IndexError, RecursionError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    raise SetupError(UNREACHABLE)


def validate(data, server=None, name=None):
    ok, message, cfg = config.validate_google_client_config(data, require_secret=True)
    if not ok:
        raise SetupError(message)
    if name is not None and (not isinstance(name, str) or not name.strip() or len(name) > 40
                             or any(unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in name)):
        raise SetupError("Use a group name of 1 to 40 printable characters.")
    return [cfg["client_id"], cfg["client_secret"], server_origin(server) if server is not None else None, name]


def pair(client, secret, server=None, name=None):
    return validate({"installed": {"client_id": client, "client_secret": secret}}, server, name)


def encode(client, secret, server=None, name=None):
    raw = json.dumps(pair(client, secret, server, name), ensure_ascii=False, separators=(",", ":")).encode()
    prefix = "QM1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    result = prefix + "." + hashlib.sha256(prefix.encode()).hexdigest()[:16]
    if len(result) > 2000:
        raise SetupError("Invitation exceeds 2000 characters.")
    return result


def decode(text):
    try:
        if not isinstance(text, str) or len(text) > 2000 or not re.fullmatch(
                r"QM1\.[A-Za-z0-9_-]+\.[0-9a-f]{16}", text):
            raise ValueError
        prefix, digest = text.rsplit(".", 1)
        if not hmac.compare_digest(hashlib.sha256(prefix.encode()).hexdigest()[:16], digest):
            raise ValueError
        fields = json.loads(base64.urlsafe_b64decode(prefix[4:] + "==").decode("utf8"))
        if not isinstance(fields, list) or len(fields) != 4 or encode(*fields) != text:
            raise ValueError
        return fields
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise SetupError(INVALID) from None


def checksum(code):
    digest = code.rsplit(".", 1)[1]
    return "-".join(digest[i:i + 4] for i in range(0, 16, 4))


def import_file(path):
    def unique(entries):
        result = dict(entries)
        if len(result) != len(entries):
            raise ValueError
        return result

    try:
        with Path(path).open("rb") as handle:
            data = handle.read(65537)
        if len(data) > 65536:
            raise ValueError
        return validate(json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique))
    except SetupError:
        raise
    except (OSError, ValueError, TypeError, RecursionError):
        raise SetupError("Choose the original Google Desktop setup file.") from None


def path():
    return config.get_user_config_dir() / "group-setup.v1"


def load():
    import win32crypt

    data = json.loads(win32crypt.CryptUnprotectData(path().read_bytes(), None, None, None, 0)[1])
    return pair(*data) if data is not None else None


def store(fields):
    """A protected null record prevents fallback to a stale legacy configuration."""
    import win32crypt

    if os.name != "nt":
        raise SetupError("This setup needs Windows protected storage.")
    if fields is not None:
        fields = pair(*fields)
    dest = path()
    sealed = win32crypt.CryptProtectData(json.dumps(fields).encode(), "QuMail group setup", None, None, None, 0)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
            tmp = Path(handle.name)
            handle.write(sealed)
        if json.loads(win32crypt.CryptUnprotectData(tmp.read_bytes(), None, None, None, 0)[1]) != fields:
            raise SetupError("Could not verify saved setup.")
        os.replace(tmp, dest)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def current():
    if path().exists():
        return load()
    cfg, _, _ = config.load_google_client_config(allow_bundled=False)
    if cfg and cfg.get("client_secret"):
        return pair(cfg["client_id"], cfg["client_secret"], config.get_directory_server_url() or None)
    return None
