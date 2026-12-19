"""Authenticated Windows user-scoped mailbox cache. No plaintext fallback."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"QuMail-Test-cache-v1\0"
_LOCK = threading.RLock()


def _scope(directory, account):
    identity = account.strip().lower()
    if not identity or "@" not in identity:
        raise ValueError("Missing account")
    digest = hashlib.sha256(MAGIC + identity.encode()).digest()
    path = Path(directory) / ("mail-" + digest.hex() + ".qmc")
    if os.name == "nt" and len(str(path.absolute())) >= 248:
        # A snapshot can exceed MAX_PATH even when its temporary file fits.
        absolute = str(path.resolve())
        if not absolute.startswith("\\\\?\\"):
            path = Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\")
                        else "\\\\?\\" + absolute)
    return path, digest


def save(directory, account, rows):
    import win32crypt
    path, scope = _scope(directory, account)
    with _LOCK:
        key = AESGCM.generate_key(bit_length=256)
        wrapped = win32crypt.CryptProtectData(key, None, scope, None, None, 1)
        header = MAGIC + len(wrapped).to_bytes(4, "big") + wrapped
        nonce = os.urandom(12)
        data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
        ciphertext = AESGCM(key).encrypt(nonce, data, header + scope)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                tmp = Path(stream.name)
                stream.write(header)
                stream.write(nonce)
                stream.write(ciphertext)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return path


def load(directory, account):
    import win32crypt
    path, scope = _scope(directory, account)
    with _LOCK:
        if not path.exists():
            return []
        blob = path.read_bytes()
    start = len(MAGIC) + 4
    size = int.from_bytes(blob[len(MAGIC):start], "big")
    end = start + size
    if not blob.startswith(MAGIC) or not 0 < size <= 65536 or len(blob) < end + 28:
        raise ValueError("Invalid cache framing")
    key = win32crypt.CryptUnprotectData(blob[start:end], scope, None, None, 1)[1]
    plain = AESGCM(key).decrypt(blob[end:end+12], blob[end+12:], blob[:end] + scope)
    rows = json.loads(plain)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid cache content")
    return rows
