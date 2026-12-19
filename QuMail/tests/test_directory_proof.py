import base64
import hashlib

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from services.directory.server import DirectoryService


def proof():
    service = DirectoryService()
    email = "test@example.invalid"
    chal = service.issue_challenge(email)
    key = ed25519.Ed25519PrivateKey.generate()
    cert = "primary+signing+encryption"
    digest = hashlib.sha256(cert.encode()).hexdigest()
    binding = hashlib.sha256(
        f"QUMAIL-POP-v2:{email}:{chal['nonce']}:fp:{digest}:QM-OPENPGP-PQ-v1:"
        f"{chal['audience']}:{chal['issued_utc']}:{chal['expires_utc']}".encode()
    ).digest()
    args = dict(challenge_id=chal["challenge_id"], email=email, certificate_armor=cert,
                fingerprint="fp", pop_signature=base64.b64encode(key.sign(binding)).decode(),
                primary_public_key_raw=key.public_key().public_bytes_raw())
    return service, args


@pytest.mark.parametrize("field,value", [
    ("primary_public_key_raw", None),
    ("primary_public_key_raw", ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw()),
    ("pop_signature", ""),
    ("certificate_armor", "primary+signing+other"),
])
def test_missing_or_mismatched_proof(field, value):
    service, args = proof()
    args[field] = value
    with pytest.raises(ValueError, match="Proof of Possession"):
        service.register_key(**args)
    assert not service.records


def test_replayed_proof():
    service, args = proof()
    assert service.register_key(**args)["status"] == "enrolled"
    with pytest.raises(ValueError, match="replay"):
        service.register_key(**args)


def test_expired_proof():
    service, args = proof()
    service.challenges[args["challenge_id"]]["expires_utc"] = "2000-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="expired"):
        service.register_key(**args)
    assert not service.records
