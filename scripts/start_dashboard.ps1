param(
    [int]$Port = 8000,
    [switch]$RebuildFrontend
)
$ErrorActionPreference = "Stop"
if (Test-Path "C:\Program Files\nodejs") {
    $env:Path = "C:\Program Files\nodejs;" + $env:Path
}
if ($RebuildFrontend -or -not (Test-Path "frontend\dist\index.html")) {
    Write-Host "Building frontend production bundle into frontend\dist..."
    Push-Location "frontend"
    try {
        npm run build
    } finally {
        Pop-Location
    }
}
Write-Host "Launching unified PS-12 Dashboard (FastAPI + React SPA) at http://127.0.0.1:$Port ..."
python "scripts/start_dashboard_backend.py" --host 127.0.0.1 --port $Port

