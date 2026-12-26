$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonPath = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Missing virtual environment: venv\Scripts\python.exe'
}
$env:RVE_PYTHON = $pythonPath
$env:RVE_FFMPEG = (Get-Command ffmpeg -ErrorAction Stop).Source
$env:PYTHONIOENCODING = 'utf-8'
& $pythonPath 'REAL-Video-Enhancer.py'
exit $LASTEXITCODE
