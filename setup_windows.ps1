# Windows Automated Setup Script (Local AI Mode default)
$ErrorActionPreference = "Stop"

Write-Host "==> 1. Creating Python 3.11+ virtual environment (.venv)..." -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

$venvPython = Join-Path (Resolve-Path ".venv") "Scripts\python.exe"
$venvPip = Join-Path (Resolve-Path ".venv") "Scripts\pip.exe"

Write-Host "==> 2. Upgrading pip and installing Python dependencies..." -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip
& $venvPip install -e ".[dev]"

Write-Host "==> 3. Installing spaCy English NER model (en_core_web_sm)..." -ForegroundColor Cyan
& $venvPython -m spacy download en_core_web_sm

Write-Host "==> 4. Creating default backend .env from .env.example if missing..." -ForegroundColor Cyan
if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "    Created .env (LLM_ENABLED=false local mode). Edit .env later if enabling OpenAI." -ForegroundColor Yellow
}

Write-Host "==> 5. Running Alembic database migrations (0001 -> 0002)..." -ForegroundColor Cyan
$env:DATABASE_URL = if ($env:DATABASE_URL) { $env:DATABASE_URL } else { "sqlite:///./recourse_db.sqlite" }
& $venvPython -m alembic upgrade head

Write-Host "==> 6. Installing Frontend npm dependencies..." -ForegroundColor Cyan
Push-Location "frontend"
npm install
Pop-Location

Write-Host ""
Write-Host "Setup complete!" -ForegroundColor Green
Write-Host "Run Backend : .venv\Scripts\uvicorn.exe backend.app.main:app --host 127.0.0.1 --port 8000"
Write-Host "Run Frontend: npm --prefix frontend run dev -- --port 5173"

