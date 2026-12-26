<#
.SYNOPSIS
  Installs ueforge, then builds, compiles, imports and scaffolds what changed. -Full processes everything.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
#>
param([switch]$Full)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$ForceArgs = @(if ($Full) { "--force" })

# $ErrorActionPreference does not stop on a failing native command, so check each exit code.
function Assert-Ok([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed with exit code $LASTEXITCODE" }
}

python -m pip install --upgrade --pre ueforge
Assert-Ok "pip install ueforge"
ueforge doctor
Assert-Ok "ueforge doctor"
ueforge verify
Assert-Ok "ueforge verify"
ueforge build-assets @ForceArgs
Assert-Ok "ueforge build-assets"
ueforge build-cpp
Assert-Ok "ueforge build-cpp"
ueforge sync-ue5 @ForceArgs
Assert-Ok "ueforge sync-ue5"
ueforge scaffold-ue5 @ForceArgs
Assert-Ok "ueforge scaffold-ue5"

# On a first run the sounds were imported before their attenuation existed. This picks up only those.
ueforge sync-ue5
Assert-Ok "ueforge sync-ue5 (second pass)"
