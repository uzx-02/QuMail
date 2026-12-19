"""Offline checks using disposable identities and normal provider entry points."""
import base64
import pytest
from cryptography.exceptions import InvalidTag
from research.validation import run_fresh_proof_benchmarks as p
from core.crypto_envelope.model import Failure, Code
from tests.test_cryptographic_roundtrip import (
    crypto_env, test_duplicate_message_replay_detection as check_duplicate,
)

def test_replay_classification(crypto_env):
    """Duplicate transport delivery is flagged while preserving inbox readability."""
    check_duplicate(crypto_env)

@pytest.fixture(scope="module")
def keys():
    return p.generate(p.sender),p.generate(p.recipient)

def rejects(fn):
    with pytest.raises(Failure) as exc:
        fn()
    assert exc.value.code == Code.PROVIDER

def test_ciphertext_bit(keys):
    a,b=keys
    _,armor,_=p.roundtrip(a,b,1024)
    raw=bytearray(p.binary(armor))
    offset,tag,body=list(p.packets(raw))[-1]
    assert tag==18 and body[0]==2
    raw[len(raw)-len(body)+40] ^= 1
    altered=b"-----BEGIN PGP MESSAGE-----\n\n"+base64.encodebytes(raw)+b"-----END PGP MESSAGE-----\n"
    rejects(lambda:p.call("open",certificate=b["secret"],sender=a["public"],data=altered))

def test_other_signer(keys):
    a,b=keys
    _,armor,_=p.roundtrip(a,b,1024)
    rejects(lambda:p.call("open",certificate=b["secret"],sender=b["public"],data=armor))

@pytest.mark.parametrize("count,length",[(5,64),(1,65537)])
def test_seal_bounds(keys,count,length):
    a,b=keys
    rejects(lambda:p.call("seal",certificate=a["secret"],recipients=[b["public"]]*count,data=bytes(length)))

def test_chunk_tag_and_fragment():
    _,cipher,pairs=p.weblink(1024)
    iv,chunk,aad=pairs[0]
    with pytest.raises(InvalidTag):
        cipher.decrypt(iv,chunk[:-1]+bytes([chunk[-1]^1]),aad)
    wrong_index=aad.rsplit(b":",1)[0]+b":1"
    with pytest.raises(InvalidTag):
        cipher.decrypt(iv,chunk,wrong_index)
