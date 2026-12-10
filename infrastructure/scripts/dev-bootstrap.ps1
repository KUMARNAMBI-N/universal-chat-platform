# Local Windows PowerShell bootstrap helper
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}

Write-Host "Starting PostgreSQL, Redis, and MinIO containers..."
docker compose up -d postgres redis minio

Write-Host "Bootstrap complete. Next:"
Write-Host "  Backend : cd backend; .venv\Scripts\Activate.ps1; alembic upgrade head; uvicorn app.main:app --reload"
Write-Host "  Frontend: cd frontend; npm run dev"
