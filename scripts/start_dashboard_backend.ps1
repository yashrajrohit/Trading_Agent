param(
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
Write-Host "Starting PS-12 Quant Research Dashboard Backend (RESEARCH_ONLY) on http://127.0.0.1:$Port ..."
python "scripts/start_dashboard_backend.py" --host 127.0.0.1 --port $Port

