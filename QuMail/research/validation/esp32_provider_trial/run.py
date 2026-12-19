"""Build a throwaway provider with a private copy of the pinned Sequoia source."""
import hashlib

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NATIVE = ROOT / "native/unified_crypto"


def substitute(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Unexpected pinned source around " + old[:50])
    return source.replace(old, new)


def build(work):
    cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    crate, = (cargo_home / "registry/cache").glob("*/sequoia-openpgp-2.4.1.crate")
    expected = "0fbc8f9818a6fad141d85993777ba298ee52c80a09bd23d45dda461a6b7c83cb"
    if hashlib.sha256(crate.read_bytes()).hexdigest() != expected:
        raise ValueError("Sequoia crate checksum mismatch")
    import tarfile
    with tarfile.open(crate) as archive:
        archive.extractall(work, filter="data")
    sq = work / "sequoia-openpgp-2.4.1"
    path = sq / "src/crypto/backend/rust/asymmetric.rs"
    src = path.read_text(encoding="utf-8")
    for fn, old, new in [

        ("x25519_generate_key", "let secret = StaticSecret::random_from_rng(&mut OsRng);",
         """let secret = if std::env::args().nth(1).as_deref() == Some("--fixture-keygen") {
            let mut seed = [0u8; 32];
            std::io::Read::read_exact(&mut std::io::stdin(), &mut seed)?;
            StaticSecret::from(seed)
        } else {
            StaticSecret::random_from_rng(&mut OsRng)
        };"""),
        ("ed25519_generate_key", "use rand_core::OsRng as OsRng;", ""),
        ("ed25519_generate_key", "let pair = ed25519_dalek::SigningKey::generate(&mut OsRng);",
         "let mut seed = [0u8; 32]; std::io::Read::read_exact(&mut std::io::stdin(), &mut seed)?; let pair = ed25519_dalek::SigningKey::from_bytes(&seed);"),
        ("mldsa65_generate_key", "crate::crypto::random(&mut seed)?;", "std::io::Read::read_exact(&mut std::io::stdin(), &mut seed)?;"),
        ("mlkem768_generate_key", "crate::crypto::random(&mut seed)?;", "std::io::Read::read_exact(&mut std::io::stdin(), &mut seed)?;"),
    ]:
        start = src.index("fn " + fn + "(")
        end = src.index("\n    }", start)
        src = src[:start] + substitute(src[start:end], old, new) + src[end:]
    path.write_text(src, encoding="utf-8")
    manifest = (NATIVE / "Cargo.toml").read_text()
    manifest = manifest[:manifest.index("[lib]")] + manifest[manifest.index("[dependencies]"):]
    manifest = manifest.replace('name = "qumail_crypto"', 'name = "esp32-trial"')
    (work / "Cargo.toml").write_text(manifest + '\n[patch.crates-io]\nsequoia-openpgp = {path="sequoia-openpgp-2.4.1"}\n')
    shutil.copy(NATIVE / "Cargo.lock", work)
    (work / "src").mkdir()
    shutil.copy(NATIVE / "src/provider.rs", work / "src")
    shutil.copy(HERE / "main.rs", work / "src")
    subprocess.run(["cargo", "build", "--offline", "--release"], cwd=work, check=True,
                   env={**os.environ, "CARGO_TARGET_DIR": str(work / "target")})
    return work / "target/release/esp32-trial.exe"


if __name__ == "__main__":
    from verify import verify
    with tempfile.TemporaryDirectory(prefix=".trial-", dir=ROOT) as directory:
        verify(build(Path(directory)))
