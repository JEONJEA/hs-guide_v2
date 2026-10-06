$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 or newer is required.' }
    }
    & '.venv/Scripts/python.exe' -m pip install uv
    if ($LASTEXITCODE -ne 0) { throw 'uv installation failed.' }
    & '.venv/Scripts/uv.exe' sync --frozen --inexact --python '.venv/Scripts/python.exe'
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
} finally { Pop-Location }
