<#
.SYNOPSIS
Builds K35-Setup-1.0.0.msi using the WiX Toolset 3.14.

.DESCRIPTION
Steps: compile packaging\k35_msi.wxs and the heat-generated
packaging\msi_internal.wxs with candle.exe, then link with light.exe.
The PyInstaller onedir output (build\pyinstaller\dist\K35\) must already
exist (run packaging\build_installer.ps1 first).

Requirements: WiX Toolset 3.x (candle.exe + light.exe).
#>
[CmdletBinding()]
param(
    [switch]$SkipPyInstaller,
    [string]$WixDir
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$configText = Get-Content (Join-Path $Root 'backend\app\config.py') -Raw
if ($configText -match '(?m)^VERSION\s*=\s*"([^"]+)"') { $Version = $Matches[1] } else { throw 'VERSION not found in backend\app\config.py' }
Write-Host "K35 version: $Version"

# WiX toolset ----------------------------------------------------------------
if ($WixDir) {
    $wixRoot = $WixDir
} else {
    $wixRoot = Join-Path $env:TEMP 'wix314'
    if (-not (Test-Path (Join-Path $wixRoot 'candle.exe'))) {
        $discovered = Get-Command candle.exe -ErrorAction SilentlyContinue
        if ($discovered) {
            $wixRoot = Split-Path -Parent (Split-Path -Parent $discovered.Source)
            if (-not (Test-Path (Join-Path $wixRoot 'candle.exe'))) {
                $wixRoot = Join-Path $env:TEMP 'wix314'
            }
        }
    }
}
$candle = Join-Path $wixRoot 'candle.exe'
$light = Join-Path $wixRoot 'light.exe'
$heat = Join-Path $wixRoot 'heat.exe'
if (-not (Test-Path $candle)) { throw 'candle.exe not found. Download WiX Toolset 3.x binaries or pass -WixDir.' }
if (-not (Test-Path $light)) { throw 'light.exe not found. Download WiX Toolset 3.x binaries or pass -WixDir.' }
if (-not (Test-Path $heat)) { throw 'heat.exe not found. Download WiX Toolset 3.x binaries or pass -WixDir.' }

# Harvest _internal directory with heat.exe (refreshes msi_internal.wxs)
$internalDir = Join-Path $Root 'build\pyinstaller\dist\K35\_internal'
$heatOut = Join-Path $PSScriptRoot 'msi_internal.wxs'
if (-not (Test-Path $internalDir)) { throw "Missing $internalDir; run build_installer.ps1 first." }
Write-Host '[1/3] Harvesting _internal directory with heat.exe'
& $heat dir $internalDir -out $heatOut -sfrag -srd -dr INTERNAL_DIR -cg InternalFiles -nologo 2>$null
if ($LASTEXITCODE -ne 0) { throw "heat.exe failed (exit $LASTEXITCODE)." }
# Fix paths to be relative and auto-generate component GUIDs.
# heat emits Source="SourceDir\..." for every file; rewrite to a relative path.
$content = Get-Content $heatOut -Raw
$content = $content -replace 'Source="SourceDir\\', 'Source="..\build\pyinstaller\dist\K35\_internal\'
$content = $content -replace 'Guid="PUT-GUID-HERE"', 'Guid="*"'
Set-Content -Path $heatOut -Value $content
$remaining = (Select-String -Path $heatOut -Pattern 'SourceDir').Count
if ($remaining -gt 0) { throw "$remaining SourceDir references remain in msi_internal.wxs" }
Write-Host "  $(Select-String -Path $heatOut -Pattern '<Component ' | Measure-Object).Count components harvested"

# Compile --------------------------------------------------------------------
Write-Host '[2/3] Compiling WiX sources with candle.exe'
$objs = @()
foreach ($wxs in @('k35_msi.wxs', 'msi_internal.wxs')) {
    $wixobj = Join-Path $PSScriptRoot ($wxs -replace '\.wxs$', '.wixobj')
    & $candle -nologo -ext WixUtilExtension -ext WixUIExtension "-dVersion=$Version" -o $wixobj (Join-Path $PSScriptRoot $wxs) 2>$null
    if ($LASTEXITCODE -ne 0) { throw "candle.exe failed for $wxs (exit $LASTEXITCODE)." }
    $objs += $wixobj
    Write-Host "  $wxs -> $wixobj"
}

# Link -----------------------------------------------------------------------
$msiOut = Join-Path $Root "dist-installer\K35-Setup-$Version.msi"
Write-Host '[3/3] Linking MSI with light.exe'
# ICE38/ICE64/ICE91 are intentionally skipped for the heat-harvested per-user
# file tree: this is a per-user, non-advertised bundle installed under
# LocalAppData by design (no UAC). Authored components still use HKCU registry
# KeyPaths and explicit RemoveFolder records. All real link errors remain fatal.
& $light -nologo -ext WixUtilExtension -ext WixUIExtension `
    -sice:ICE38 -sice:ICE64 -sice:ICE91 `
    -o $msiOut $objs 2>$null
if ($LASTEXITCODE -ne 0) { throw "light.exe failed (exit $LASTEXITCODE)." }
if (-not (Test-Path $msiOut)) { throw "MSI not produced at $msiOut." }

$setupMb = [math]::Round(((Get-Item $msiOut).Length / 1MB), 1)
Write-Host ''
Write-Host "MSI: $msiOut ($setupMb MB)"
