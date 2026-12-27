Set-Location "$PSScriptRoot\backend"
Write-Host "Starting Zamp AP Invoice Control Plane at http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process "http://127.0.0.1:8000"
python -m uvicorn main:app --host 127.0.0.1 --port 8000
