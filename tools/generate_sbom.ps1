[CmdletBinding()]
param([string]$OutputDirectory = (Join-Path $env:TEMP 'QuMail-SBOM'))

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$syft = (Get-Command syft -CommandType Application -ErrorAction Stop).Source
$destination = (New-Item -ItemType Directory -Force -Path $OutputDirectory).FullName
$inputs = [ordered]@{
    'python-runtime' = 'QuMail/packaging/requirements-runtime.lock'
    'python-dev' = 'QuMail/packaging/requirements-dev.lock'
    'android' = 'QuMail_App/package-lock.json'
    'worker' = 'QuMail/cloud_directory/package-lock.json'
    'frontend' = 'QuMail/frontend/package-lock.json'
    'crypto_provider' = 'QuMail/native/crypto_provider/Cargo.lock'
    'vault_provider' = 'QuMail/native/vault_provider/Cargo.lock'
    'unified_crypto' = 'QuMail/native/unified_crypto/Cargo.lock'
}

# Copy only lockfiles to new, isolated directories. Syft recognizes Python's
# requirements.txt filename. Never inventory installed modules or user files.
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$previous = $env:SYFT_CHECK_FOR_APP_UPDATE
$previousDev = $env:SYFT_JAVASCRIPT_INCLUDE_DEV_DEPENDENCIES
try {
    $env:SYFT_JAVASCRIPT_INCLUDE_DEV_DEPENDENCIES = 'true'
    $env:SYFT_CHECK_FOR_APP_UPDATE = 'false'
    foreach ($entry in $inputs.GetEnumerator()) {
        $name = $entry.Key
        $source = Join-Path $root $entry.Value
        $leaf = if ($name.StartsWith('python-')) { 'requirements.txt' } else { Split-Path -Leaf $source }
        $stage = (New-Item -ItemType Directory -Path (Join-Path $temp $name) -Force).FullName
        Copy-Item -LiteralPath $source -Destination (Join-Path $stage $leaf)
        $output = Join-Path $destination "$name.cdx.json"
        & $syft scan "dir:$stage" --source-name $name --output "cyclonedx-json=$output" --quiet
        if ($LASTEXITCODE -ne 0) { throw "Syft failed for $name" }
        $bom = Get-Content -Raw -LiteralPath $output | ConvertFrom-Json
        if ($bom.bomFormat -ne 'CycloneDX' -or !$bom.components.Count) {
            throw "Missing or empty CycloneDX inventory for $name"
        }
        Write-Output "$name $($bom.components.Count) components"
    }
} finally {
    $env:SYFT_CHECK_FOR_APP_UPDATE = $previous
    $env:SYFT_JAVASCRIPT_INCLUDE_DEV_DEPENDENCIES = $previousDev
    if (Test-Path -LiteralPath $temp) {
        $resolved = (Resolve-Path -LiteralPath $temp).Path
        if ($resolved -eq [System.IO.Path]::GetFullPath($temp) -and
            (Split-Path -Leaf $resolved) -match '^[0-9a-f-]{36}$') {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
