# Builds dist\BacktestLab.exe on Windows 10/11 (x64). Run via BUILD_EXE.bat in the project root.
# Needs internet access to download Python packages (and Python itself if it is not installed).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Build = Join-Path $Root "build"
New-Item -ItemType Directory -Force -Path $Build | Out-Null

function Test-Py($cmd, $args0) {
    try {
        $v = & $cmd @args0 -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$v -ge [version]"3.11") { return $true }
    } catch {}
    return $false
}

# 1) Find Python 3.11+ (or download a private copy into build\python - nothing is installed system-wide)
$Py = $null; $PyArgs = @()
foreach ($cand in @(@("py", @("-3.12")), @("py", @("-3.13")), @("py", @("-3.11")), @("python", @()))) {
    if (Test-Py $cand[0] $cand[1]) { $Py = $cand[0]; $PyArgs = $cand[1]; break }
}
if (-not $Py) {
    $Local = Join-Path $Build "python\python.exe"
    if (-not (Test-Path $Local)) {
        Write-Host "Python 3.11+ not found - downloading a private copy (CPython 3.12, python-build-standalone)..."
        $Url = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16+20261215-x86_64-pc-windows-msvc-install_only.tar.gz"
        $Tgz = Join-Path $Build "python.tar.gz"
        Invoke-WebRequest -Uri $Url -OutFile $Tgz -UseBasicParsing
        tar -xzf $Tgz -C $Build
        Remove-Item $Tgz
    }
    $Py = $Local; $PyArgs = @()
}
Write-Host "Using Python: $Py $PyArgs"

# 2) Make sure the web UI is built (a prebuilt copy ships in frontend\dist)
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location (Join-Path $Root "frontend"); npm install; npm run build; Pop-Location
    } else { throw "frontend\dist is missing and Node.js/npm is not installed. Install Node.js 22 or use the prebuilt project zip." }
}

# 3) Isolated build environment
$Venv = Join-Path $Build "venv"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) { & $Py @PyArgs -m venv $Venv }
$VPy = Join-Path $Venv "Scripts\python.exe"
& $VPy -m pip install --upgrade pip
& $VPy -m pip install -r (Join-Path $Root "backend\requirements.txt") -r (Join-Path $Root "packaging\requirements-desktop.txt") "pyinstaller>=6.10"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 4) Tests, then package
Push-Location (Join-Path $Root "backend")
& $VPy -m pytest -q
$TestRc = $LASTEXITCODE
Pop-Location
if ($TestRc -ne 0) { throw "Tests failed - not building the exe." }
& $VPy -m PyInstaller --noconfirm --clean --distpath (Join-Path $Root "dist") --workpath (Join-Path $Build "pyinstaller") (Join-Path $Root "packaging\backtest_lab.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$Exe = Join-Path $Root "dist\BacktestLab.exe"
Write-Host ""
Write-Host "Built: $Exe" -ForegroundColor Green
Write-Host "Double-click it to start Backtest Lab. Data is stored in $env:LOCALAPPDATA\BacktestLab"
