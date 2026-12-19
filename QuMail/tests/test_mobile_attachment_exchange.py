"""Offline cross-language MIME fixture. Run from QuMail with the project Python."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import pytest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from core.crypto_envelope import mime
from core.crypto_envelope.model import Attachment, Draft

@pytest.mark.parametrize("size", [33792, 5 * 1024**2, 10 * 1024**2])
def test_mobile_attachment_exchange(size):
    data = os.urandom(size)
    name = "confidential.pdf"
    ident, key, nonce = os.urandom(16).hex(), os.urandom(32), os.urandom(12)
    aad = f"QuMail-PQ-Attachment-v1/{ident}/{name}".encode()
    ciphertext = AESGCM(key).encrypt(nonce, data, aad)
    entry = dict(id=ident, name=name, size=len(data), key=key.hex(), nonce=nonce.hex(),
                 sha256=hashlib.sha256(data).hexdigest())
    attachment = Attachment("qumail_manifest.json", "application/octet-stream", json.dumps([entry]).encode())
    draft = Draft(("bob@example.invalid",), (), "Subject", "Hey", (attachment,), archive=False)
    wire = mime.build_inner("alice@example.invalid", draft, "<test@example.invalid>", "Fri, 11 Dec 2026 10:00:00 +0000")
    request = dict(inner=wire.decode(), id=ident, ciphertext=base64.urlsafe_b64encode(ciphertext).decode(),
                   data=base64.b64encode(data).decode(), name=name)
    run = subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], input=json.dumps(request),
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    reply = json.loads(run.stdout)
    received = mime.parse_inner(reply["inner"].encode())[1]
    assert received.body == "Hey"
    meta, = json.loads(received.attachments[0].data)
    assert meta["name"] == name and name not in reply["outer"]
    assert meta["id"] + ".enc" in reply["outer"]
    encrypted = base64.b64decode(reply["outer"].split("\r\n\r\n")[1])
    auth = f"QuMail-PQ-Attachment-v1/{meta['id']}/{name}".encode()
    assert AESGCM(bytes.fromhex(meta["key"])).decrypt(bytes.fromhex(meta["nonce"]), encrypted, auth) == data
