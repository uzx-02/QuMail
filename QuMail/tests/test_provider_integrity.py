import json
import struct

import pytest

import main
from core import provider_resolver as resolver


@pytest.mark.parametrize("damage", ["manifest", "binary", "cfg", "missing"])
def test_provider_preflight_rejects_tampering(tmp_path, monkeypatch, capsys, damage):
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setattr(resolver, "get_application_root", lambda: tmp_path)
    monkeypatch.setattr(resolver, "resolve_provider", lambda name: folder / (name + ".exe"))
    # Read a synthetic PE header, never execute the fixture.
    header = bytearray(512)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 60, 128)
    header[128:132] = b"PE\x00\x00"
    struct.pack_into("<H", header, 132, 0x8664)
    struct.pack_into("<H", header, 148, 240)
    struct.pack_into("<H", header, 152, 0x20B)
    struct.pack_into("<H", header, 222, 0x8160 if damage == "cfg" else 0xC160)
    entries = {}
    for name in ("qumail-vault-provider", "qumail-crypto-provider"):
        path = folder / (name + ".exe")
        path.write_bytes(header)
        entries[name] = {"binary": path.name, "size_bytes": len(header),
                         "sha256": resolver.compute_sha256(path),
                         "pe_mitigations": resolver.inspect_pe_mitigations(path)}
    manifest = {"schema_version": "1.0", "build_profile": "release", "providers": entries}
    if damage == "manifest":
        entries[name]["sha256"] = "0" * 64
    if damage == "binary":
        header[-1] ^= 1
        path.write_bytes(header)
    if damage != "missing":
        (folder / "manifest.json").write_text(json.dumps(manifest))
    assert main.main(["--check-provider"]) != 0
    output = capsys.readouterr().out
    assert "[FAIL]" in output
    assert ("CFG" if damage == "cfg" else "manifest") in output
    if damage in ("manifest", "binary"):
        assert "[OK] qumail-vault-provider" in output
