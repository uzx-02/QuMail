"""Run from repository root with the project interpreter, selecting audit or bench."""
import base64
import hashlib
import json
import platform
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.crypto_envelope import mime
from core.crypto_envelope.model import Budget, Draft
from core.crypto_envelope.provider import Provider
from core.vault.provider import Provider as Identity
from core.provider_resolver import resolve_provider
from core.cloud_directory import CloudDirectoryClient
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

OUT = Path(__file__).parent / "fresh_proof"
OUT.mkdir(exist_ok=True)
vault = Identity(resolve_provider("qumail-vault-provider"))
crypto = Provider(resolve_provider("qumail-crypto-provider"))
sender, recipient = "alice@example.invalid", "bob@example.invalid"
digest = lambda b: hashlib.sha256(b).hexdigest()

def call(op, **kw):
    return crypto.call(op, Budget(threading.Event(), time.monotonic()+30), **kw)

def generate(address):
    return vault.call("generate", address=address)

def packets(raw):
    """Decode definite-length new-format packet headers for these small fixtures."""
    i = 0
    while i < len(raw):
        start = i
        tag, n = raw[i:i+2]
        assert tag & 192 == 192
        i += 2
        if 192 <= n < 224:
            n = ((n-192)<<8) + raw[i] + 192
            i += 1
        elif n == 255:
            n = int.from_bytes(raw[i:i+4], "big")
            i += 4
        else:
            assert n < 192
        assert i+n <= len(raw)
        yield start, tag & 63, raw[i:i+n]
        i += n

def binary(armor):
    lines = armor.split(b"\n\n",1)[1].splitlines()
    return base64.b64decode(b"".join(x for x in lines if not x.startswith((b"=",b"-"))), validate=True)

def roundtrip(a,b,size):
    draft = Draft((recipient,), (), "Proof subject", "A"*size, archive=False)
    mid, date = "<proof@example.invalid>", "Fri, 11 Dec 2026 10:00:00 +0000"
    inner = mime.build_inner(sender,draft,mid,date)
    t = time.perf_counter()
    armor = call("seal",certificate=a["secret"],recipients=[b["public"]],data=inner)["data"]
    seal = (time.perf_counter()-t)*1000
    wire = mime.build_outer(sender,draft,mid,date,armor)
    _, received = mime.parse_outer(wire)
    t = time.perf_counter()
    opened = call("open",certificate=b["secret"],sender=a["public"],data=received)
    elapsed = (time.perf_counter()-t)*1000
    original = digest(draft.body.encode())
    recovered = digest(mime.parse_inner(opened["data"])[1].body.encode())
    assert original == recovered and opened["verified"] and inner == opened["data"]
    row = dict(body=size,inner=len(inner),armor=len(armor),wire=len(wire),seal_ms=seal,
               open_ms=elapsed,original_sha256=original,recovered_sha256=recovered)
    return row, armor, wire

def audit():
    a,b = generate(sender),generate(recipient)
    row,armor,wire = roundtrip(a,b,1024)
    (OUT/"message.eml").write_bytes(wire)
    for name,raw in [("sender.pgp",bytes(a["public"])),("recipient.pgp",bytes(b["public"])),("message.pgp",binary(armor))]:
        (OUT/name).write_bytes(raw)
        for offset,tag,body in packets(raw):
            print(name, "offset",offset,"tag",tag,"length",len(body),"prefix_hex",body[:42].hex())
    print("Outer:",mime.parse_outer(wire)[0].headers["Subject"],mime.parse_outer(wire)[0].headers.get_content_type())
    print("Verified round trip",row)
    print("UTC",datetime.now(timezone.utc).isoformat(),platform.platform(),sys.version)
    for p in [crypto.executable,vault.executable]:
        print(p.name,digest(p.read_bytes()))
    dbs=list((ROOT/"cloud_directory/.wrangler").rglob("*.sqlite"))
    for p in dbs:
        with sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True) as db:
            for (table,) in db.execute("select name from sqlite_master where type='table'"):
                ident='"'+table.replace('"','""')+'"'
                cols=[r[1] for r in db.execute(f"pragma table_info({ident})")]
                print("local D1",table,db.execute(f"select count(*) from {ident}").fetchone()[0],cols)

def weblink(size):
    import os
    client=CloudDirectoryClient(session_token="offline")
    source=os.urandom(size)
    posts=[]; puts=[]
    with patch.object(client,"_post",side_effect=lambda path,data,**kw: posts.append((path,data)) or {"link_id":"a"*32}), patch.object(client,"_put_bytes",side_effect=lambda path,data,**kw: puts.append((path,data))):
        url=client.create_weblink("proof",sender,recipient,attachments=[(source,"sample.bin")])["access_url"]
    keyhex=parse_qs(urlsplit(url).fragment)["key"][0]
    key=bytes.fromhex(keyhex)
    captured=json.dumps(posts).encode()+b"".join(p.encode()+v for p,v in puts)
    assert all(x not in captured for x in (key,keyhex.encode(),base64.b64encode(key)))
    cipher=AESGCM(key)
    assert parse_qs(urlsplit(url).fragment)["chunk_aad"] == ["1"]
    pairs=[]
    for path, ciphertext in puts:
        parsed=urlsplit(path)
        _,link,_,attachment,_,index=parsed.path.split("/")[-6:]
        aad=f"{link}:{attachment}:{index}".encode()
        pairs.append((base64.urlsafe_b64decode(parse_qs(parsed.query)["iv"][0]),ciphertext,aad))
    recovered=b"".join(cipher.decrypt(iv,v,aad) for iv,v,aad in pairs)
    assert digest(source)==digest(recovered)
    return dict(bytes=size,chunks=len(puts),ciphertext=sum(len(v) for _,v in puts),iv_bytes=sum(len(iv) for iv,_,_ in pairs),original_sha256=digest(source),recovered_sha256=digest(recovered)),cipher,pairs

def bench():
    a,b=generate(sender),generate(recipient)
    rows=[]; key_ms=[]; links=[]
    for _ in range(20):
        t=time.perf_counter()
        generate(sender)
        key_ms.append((time.perf_counter()-t)*1000)
        for size in (1024,10240,46080):
            rows.append(roundtrip(a,b,size)[0])
        for size in (1<<20,10<<20):
            links.append(weblink(size)[0])
    (OUT/"samples.json").write_text(json.dumps(dict(rows=rows,key_ms=key_ms,links=links),indent=2))

if __name__=="__main__":
    {"audit":audit,"bench":bench}[sys.argv[1]]()
