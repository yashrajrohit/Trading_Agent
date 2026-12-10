$ErrorActionPreference = "Stop"
if (Test-Path "C:\Program Files\nodejs") {
    $env:Path = "C:\Program Files\nodejs;" + $env:Path
}
Push-Location "frontend"
try {
    Write-Host "Starting PS-12 Vite Dev Server on http://127.0.0.1:5173 (proxying /api -> 127.0.0.1:8000)..."
    npm run dev
} finally {
    Pop-Location
}

