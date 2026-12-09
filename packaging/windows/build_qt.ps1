# Compatibility entry point; all Windows builds use the same release target.
& (Join-Path $PSScriptRoot "build_exe.ps1")
exit $LASTEXITCODE
