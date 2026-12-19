# Build with MSVC in a child PowerShell process so build variables stay local.
[CmdletBinding()]
param([switch]$EnablePeerVerification)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
$cargo = (Get-Command cargo -CommandType Application).Source
if (!$env:OPENSSL_DIR -or !$env:LIBCLANG_PATH -or
    !(Test-Path -LiteralPath "$env:LIBCLANG_PATH/libclang.dll")) {
    throw 'Set OPENSSL_DIR and LIBCLANG_PATH as described in native/CONTEXT.md.'
}
if (!$env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR = Join-Path $root 'target' }
$env:CARGO_TARGET_DIR = [IO.Path]::GetFullPath($env:CARGO_TARGET_DIR)
$env:OPENSSL_NO_VENDOR = '1'
$env:RUSTFLAGS = '-C control-flow-guard=yes -C link-arg=/guard:cf'
$env:PATH = "$env:OPENSSL_DIR/bin;$env:PATH"
$hash = (Get-FileHash -LiteralPath "$env:OPENSSL_DIR/lib/libcrypto.lib" -Algorithm SHA256).Hash
$dlls = @{}
switch ($hash) {
    '5CEB47B86BEC9B3B8D6E666E718947391C59F8763BE1347B0E3C2A692E022241' {
        $env:OPENSSL_STATIC = '1'
    }
    '156DE4B467BC13C43D7CED9433F9190E15B33EB86BFACABD0AD06A83FBC08F21' {
        # Anaconda win-64 openssl 3.5.9 hbb43b14_0 import libraries and DLLs.
        $env:OPENSSL_STATIC = '0'
        $dlls = @{
            'libcrypto-3-x64.dll' = '196AB29E5086890AC6B8F55BD97143D4AB028A64BBE68074CDBE8A3DB624CBAB'
            'libssl-3-x64.dll' = '936601CD9E4C5CDDF68E06E171AAD73C22F0FC3E9B371B4C6B4681CEC8FCB678'
        }
        if ((Get-FileHash "$env:OPENSSL_DIR/lib/libssl.lib").Hash -ne '7D566AAB3EFEFF948D6C738E3FBE58530B96B84052153BB384F4A3F9C1B39888') {
            throw 'OpenSSL import library hash mismatch.'
        }
        foreach ($file in $dlls.Keys) {
            if ((Get-FileHash "$env:OPENSSL_DIR/bin/$file").Hash -ne $dlls[$file]) {
                throw "OpenSSL hash mismatch for $file"
            }
        }
    }
    default { throw 'Unrecognized OpenSSL 3.5.9 libcrypto.lib digest. See native/CONTEXT.md.' }
}

$features = @()
if ($EnablePeerVerification) { $features = @('--features','peer-verification') }
foreach ($crate in 'vault_provider','crypto_provider') {
    & $cargo build --manifest-path "native/$crate/Cargo.toml" --locked --release @features
    if ($LASTEXITCODE) { throw "Release build failed for $crate" }
}
$bin = New-Item -ItemType Directory -Force -Path (Join-Path $root 'bin')
foreach ($file in $dlls.Keys) {
    Copy-Item -LiteralPath "$env:OPENSSL_DIR/bin/$file" -Destination $bin.FullName -Force
}
foreach ($provider in 'qumail-vault-provider','qumail-crypto-provider') {
    Copy-Item -LiteralPath "$env:CARGO_TARGET_DIR/release/$provider.exe" -Destination $bin.FullName -Force
}

@'
import json, os, subprocess, tomllib
from datetime import datetime, timezone
from pathlib import Path
from core.provider_resolver import compute_sha256, inspect_pe_mitigations, require_integrity

def output(*args):
    return subprocess.check_output(args, text=True).strip()

manifest = {
    "schema_version": "1.0", "generated_utc": datetime.now(timezone.utc).isoformat(),
    "compiler": output("rustc", "--version") + " / " + output("cargo", "--version"),
    "toolchain": output("rustup", "show", "active-toolchain").split()[0],
    "build_profile": "release", "rustflags": os.environ["RUSTFLAGS"],
    "providers": {}, "runtime_dlls": {}, "crypto_libraries": {"openssl": "3.5.9"},
}
if os.environ["OPENSSL_STATIC"] == "0":
    for file in ("libcrypto-3-x64.dll", "libssl-3-x64.dll"):
        manifest["runtime_dlls"][file] = compute_sha256(Path("bin", file))
for name in ("vault_provider", "crypto_provider"):
    crate = Path("native", name)
    packages = tomllib.loads((crate / "Cargo.lock").read_text())["package"]
    for package in packages:
        if package["name"] in ("sequoia-openpgp", "ml-dsa", "rsa", "crypto-bigint"):
            manifest["crypto_libraries"][package["name"].replace("-", "_")] = package["version"]
    package = tomllib.loads((crate / "Cargo.toml").read_text())["package"]
    binary = Path("bin", package["name"] + ".exe")
    manifest["providers"][package["name"]] = {
        "binary": binary.name, "version": package["version"], "size_bytes": binary.stat().st_size,
        "sha256": compute_sha256(binary), "pe_mitigations": inspect_pe_mitigations(binary),
    }
Path("bin/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
from core.provider_resolver import verify_provider
for name in manifest["providers"]:
    info = verify_provider(name)
    if Path(info["path"]).resolve() != Path("bin", name + ".exe").resolve():
        raise RuntimeError("Clear provider overrides before building")
    require_integrity(info)
'@ | python -
if ($LASTEXITCODE) { throw 'Provider manifest or release mitigation verification failed.' }
Write-Output 'Verified both release providers in bin.'
