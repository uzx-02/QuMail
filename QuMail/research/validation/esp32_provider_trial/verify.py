"""Disposable IPC only. Compare component public bytes and verify both send directions."""
import base64
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from core.crypto_envelope.model import Budget
from core.crypto_envelope.provider import Provider
from core.vault.provider import Provider as Vault


def verify(executable):
    def trial(op, seeds=b"", **fields):
        data = json.dumps(dict(op=op, **fields)).encode() + b"\n" + seeds
        proc = subprocess.run([executable] + (["--fixture-keygen"] if op == "generate" else []), input=data, capture_output=True, timeout=60)
        if proc.returncode:
            raise RuntimeError(f"Trial {op} failed: {proc.stderr.decode()[:400]}")
        return json.loads(proc.stdout)

    def identity(os_input, sample):
        # Separate HMAC blocks supply the six component constructors in pinned order.
        stream = b"".join(hmac.digest(os_input, b"QuMail disposable trial v1" + sample
                                      + bytes([i]), "sha256") for i in range(7))
        return trial("generate", stream)

    if sys.argv[1:] == ["--board-stdin"]:
        fixture = base64.b64decode(sys.stdin.buffer.readline().strip(), validate=True)
        print("Using live sample from serial handshake helper")
    elif len(sys.argv) == 2:
        result = subprocess.run(["pwsh", "-NoProfile", "-File", str(HERE / "read_board.ps1"),
                                 sys.argv[1]], check=True, capture_output=True, timeout=60)
        fixture = base64.b64decode(result.stdout.strip(), validate=True)
        print("Live ESP32 handshake and 32-byte read passed on", sys.argv[1])
    else:
        fixture = (HERE.parent / "fresh_proof/esp32_sample.bin").read_bytes()[:32]
        print("Using recorded ESP32 sample")
    assert len(fixture) == 32
    changed = bytes([fixture[0] ^ 1]) + fixture[1:]
    os_input = os.urandom(32)
    a = identity(os_input, fixture)
    repeat = identity(os_input, fixture)
    alternate = identity(os_input, changed)
    labels = ["primary Ed25519", "primary ML-DSA-65", "signing Ed25519",
              "signing ML-DSA-65", "transport X25519", "transport ML-KEM-768"]
    # The test provider returns primary, signing, then transport components.
    assert len(a["parts"]) == 6
    assert a["parts"] == repeat["parts"]
    for label, left, right in zip(labels, a["parts"], alternate["parts"], strict=True):
        assert left != right, label
        print(label, "repeat identical; modified sample different")

    peer = Vault(ROOT / "bin/qumail-vault-provider.exe").call("generate", address="stock@example.invalid")
    stock = Provider(ROOT / "bin/qumail-crypto-provider.exe")
    def call(op, **kwargs):
        return stock.call(op, Budget(threading.Event(), time.monotonic()+30), **kwargs)
    msg = b"ESP32 isolated interop " + os.urandom(32)
    armored = call("seal", certificate=peer["secret"], recipients=[a["public"]], data=msg)["data"]
    lines = armored.split(b"\n\n", 1)[1].splitlines()
    packet = base64.b64decode(b"".join(x for x in lines if not x.startswith((b"=", b"-"))))
    assert bytes(trial("open", secret=a["secret"], sender=peer["public"], packet=list(packet))) == msg
    print("Stock seal -> trial open: PASS")
    packet = bytes(trial("seal", secret=a["secret"], recipient=peer["public"], body=list(msg)))
    armor = b"-----BEGIN PGP MESSAGE-----\n\n"+base64.encodebytes(packet)+b"-----END PGP MESSAGE-----\n"
    result = call("open", certificate=peer["secret"], sender=a["public"], data=armor)
    assert result["verified"] and result["data"] == msg
    print("Trial seal -> stock open: PASS")
