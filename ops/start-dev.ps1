$ErrorActionPreference = 'Stop'
$taskProjectRoot = Split-Path $PSScriptRoot -Parent
$taskRuntimeRoot = Join-Path $PSScriptRoot 'runtime'
[System.IO.Directory]::CreateDirectory($taskRuntimeRoot) | Out-Null
$taskBackendPython = Join-Path $taskProjectRoot 'backend/.venv/Scripts/python.exe'
$taskFrontendVite = Join-Path $taskProjectRoot 'frontend/node_modules/vite/bin/vite.js'
$taskNodeProgram = (Get-Command node -ErrorAction Stop).Source
if (-not (Test-Path -LiteralPath $taskBackendPython)) { throw 'Run backend/setup.ps1 first.' }
if (-not (Test-Path -LiteralPath $taskFrontendVite)) { throw 'Run npm ci in frontend first.' }
$taskProcesses = @()
$taskBackendListener = Get-NetTCPConnection -LocalPort 8081 -State Listen -ErrorAction SilentlyContinue
if ($taskBackendListener) {
    $taskExistingApi = Invoke-RestMethod 'http://127.0.0.1:8081/v3/api-docs'
    if ($taskExistingApi.info.title -ne 'HSU Guide v2') { throw 'Port 8081 is already occupied by another application.' }
} else {
    $taskProcess = Start-Process -FilePath $taskBackendPython -ArgumentList @('-m','hsu_guide.cli','serve','--port','8081') -WorkingDirectory (Join-Path $taskProjectRoot 'backend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRuntimeRoot 'backend.stdout.log') -RedirectStandardError (Join-Path $taskRuntimeRoot 'backend.stderr.log') -PassThru
    $taskProcesses += [pscustomobject]@{Service='backend';Pid=$taskProcess.Id;Executable=$taskBackendPython}
}
$taskFrontendListener = Get-NetTCPConnection -LocalPort 5174 -State Listen -ErrorAction SilentlyContinue
if (-not $taskFrontendListener) {
    $taskProcess = Start-Process -FilePath $taskNodeProgram -ArgumentList @($taskFrontendVite,'--host','127.0.0.1') -WorkingDirectory (Join-Path $taskProjectRoot 'frontend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRuntimeRoot 'frontend.stdout.log') -RedirectStandardError (Join-Path $taskRuntimeRoot 'frontend.stderr.log') -PassThru
    $taskProcesses += [pscustomobject]@{Service='frontend';Pid=$taskProcess.Id;Executable=$taskNodeProgram}
}
if ($taskProcesses.Count -gt 0) { $taskProcesses | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $taskRuntimeRoot 'processes.json') -Encoding utf8 }
Write-Output 'Frontend: http://127.0.0.1:5174/'
Write-Output 'Backend: http://127.0.0.1:8081/swagger-ui.html'
