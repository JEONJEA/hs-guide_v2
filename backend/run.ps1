param([int]$Port = 8081)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/.venv/Scripts/python.exe" -m hsu_guide.cli serve --port $Port
