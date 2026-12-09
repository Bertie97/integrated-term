$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "../..")
try {
    py -m pip install -r packaging/qt-requirements.txt pyinstaller
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    py -m PyInstaller --noconfirm packaging/integrated-term.spec
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
