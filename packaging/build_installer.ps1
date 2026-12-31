<#
.SYNOPSIS
Builds K35.exe and the client installer dist-installer\K35-Setup-<version>.exe.

.DESCRIPTION
Steps: refresh the setup guide HTML, build the React frontend (unless -SkipFrontend),
run PyInstaller (unless -SkipPyInstaller) and compile the Inno Setup installer.
Requirements: .venv with packaging\requirements-build.txt, Node.js for the frontend,
and Inno Setup 6 (ISCC.exe).

.EXAMPLE
powershell -ExecutionPolicy Bypass -File packaging\build_installer.ps1
#>
[CmdletBinding()]
param(
    [switch]$SkipFrontend,
    [switch]$SkipPyInstaller
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# Python 3.11 venv is required: cryptography on Python 3.15 needs python3t.dll
# which no longer exists, breaking PyInstaller bundles. Use .venv311.
$py = Join-Path $Root '.venv311\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Python 3.11 venv not found at $py. Create it with: C:\Path\To\Python311\python.exe -m venv .venv311; .venv311\Scripts\python -m pip install -r packaging\requirements-build.txt" }

$configText = Get-Content (Join-Path $Root 'backend\app\config.py') -Raw
if ($configText -match '(?m)^VERSION\s*=\s*"([^"]+)"') { $Version = $Matches[1] } else { throw 'VERSION not found in backend\app\config.py' }
Write-Host "K35 version: $Version"

# 1. Icon -------------------------------------------------------------------
$icon = Join-Path $PSScriptRoot 'k35.ico'
if (-not (Test-Path $icon)) {
    Write-Host '[1/5] Generating packaging\k35.ico'
    & $py (Join-Path $PSScriptRoot 'make_icon.py')
    if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed (is Pillow installed?).' }
} else {
    Write-Host '[1/5] Icon packaging\k35.ico present'
}

# 2. Setup guide HTML ---------------------------------------------------------
Write-Host '[2/5] Building docs\K35-Setup-Guide.html'
& $py (Join-Path $PSScriptRoot 'make_guide.py')
if ($LASTEXITCODE -ne 0) { throw 'Guide conversion failed.' }

# 3. Frontend -----------------------------------------------------------------
$distIndex = Join-Path $Root 'frontend\dist\index.html'
if ($SkipFrontend) {
    Write-Host '[3/5] Skipping frontend build (-SkipFrontend)'
    if (-not (Test-Path $distIndex)) { throw 'frontend\dist\index.html is missing; run without -SkipFrontend.' }
} else {
    Write-Host '[3/5] Building frontend (npm)'
    $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    if (-not $npm) { $npm = 'npm' }
    Push-Location (Join-Path $Root 'frontend')
    $prevNpmLogLevel = $env:npm_config_loglevel
    $env:npm_config_loglevel = 'error'  # hide npm's own notices; keep Vite output
    try {
        if (-not (Test-Path 'node_modules')) {
            if (Test-Path 'package-lock.json') { & $npm ci } else { & $npm install }
            if ($LASTEXITCODE -ne 0) { throw 'npm install failed.' }
        }
        & $npm run build
        if ($LASTEXITCODE -ne 0) { throw 'npm run build failed.' }
    } finally {
        $env:npm_config_loglevel = $prevNpmLogLevel
        Pop-Location
    }
    if (-not (Test-Path $distIndex)) { throw 'frontend build did not produce dist\index.html.' }
}

# 4. PyInstaller --------------------------------------------------------------
$distDir = Join-Path $Root 'build\pyinstaller\dist'
$exePath = Join-Path $distDir 'K35\K35.exe'
if ($SkipPyInstaller) {
    Write-Host '[4/5] Skipping PyInstaller build (-SkipPyInstaller)'
    if (-not (Test-Path $exePath)) { throw "Missing $exePath; run without -SkipPyInstaller." }
} else {
    Write-Host '[4/5] Packaging K35.exe with PyInstaller'
    & $py -c 'import PyInstaller' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller is not installed in .venv. Run: .venv\Scripts\python -m pip install -r packaging\requirements-build.txt' }
    & $py -m PyInstaller --noconfirm --clean --log-level WARN `
        --distpath $distDir `
        --workpath (Join-Path $Root 'build\pyinstaller\work') `
        (Join-Path $PSScriptRoot 'k35.spec')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (exit $LASTEXITCODE)." }
    if (-not (Test-Path $exePath)) { throw "PyInstaller did not produce $exePath." }
}

# 5. Inno Setup installer -----------------------------------------------------
Write-Host '[5/5] Compiling installer with Inno Setup'
$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) { throw 'ISCC.exe not found. Install Inno Setup 6 first: winget install JRSoftware.InnoSetup -e --scope user' }

& $iscc "/DMyAppVersion=$Version" '/Qp' (Join-Path $PSScriptRoot 'k35_installer.iss')
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compile failed (exit $LASTEXITCODE)." }

$installer = Join-Path $Root "dist-installer\K35-Setup-$Version.exe"
if (-not (Test-Path $installer)) { throw "Installer not produced at $installer." }

$bundleMb = [math]::Round(((Get-ChildItem (Join-Path $distDir 'K35') -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
$setupMb = [math]::Round(((Get-Item $installer).Length / 1MB), 1)
Write-Host ''
Write-Host "App folder : $(Join-Path $distDir 'K35') ($bundleMb MB)"
Write-Host "Installer  : $installer ($setupMb MB)"
