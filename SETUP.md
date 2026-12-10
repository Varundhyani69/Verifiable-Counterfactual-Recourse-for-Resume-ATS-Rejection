# Local Setup & Installation Guide (Windows & Linux)

The platform runs **100% locally without any paid API keys** (`LLM_ENABLED=false` by default). Optional OpenAI integration can be toggled later in `.env` without modifying source code.

---

## Prerequisites

- **Python 3.11+**
- **Node.js 18+ / npm**
- **Optional (OCR for scanned PDFs)**: [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) on `PATH`
- **Database**: SQLite (default for local development) or PostgreSQL 15+

---

## Option A: Windows Automated Setup

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\setup_windows.ps1
```

## Option B: Manual Setup (Windows PowerShell 5.1+)

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install backend + dev dependencies
pip install --upgrade pip
pip install -e ".[dev]"

# 3. Install spaCy language model
python -m spacy download en_core_web_sm

# 4. Copy .env template
Copy-Item .env.example .env

# 5. Initialize SQLite database via Alembic
$env:DATABASE_URL = "sqlite:///./recourse_db.sqlite"
alembic upgrade head

# 6. Install frontend packages
npm --prefix frontend install
```

## Option C: Manual Setup (Linux / macOS)

```bash
# 1. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install backend packages and spaCy model
pip install --upgrade pip
pip install -e ".[dev]"
python -m spacy download en_core_web_sm

# 3. Environment and migrations
cp .env.example .env
export DATABASE_URL="sqlite:///./recourse_db.sqlite"
alembic upgrade head

# 4. Frontend dependencies
npm --prefix frontend install
```

---

## Running the Application

### 1. Start FastAPI Backend (`http://127.0.0.1:8000`)

```powershell
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

> First ATS analysis or verification downloads HuggingFace Sentence-BERT (`all-MiniLM-L6-v2`) and Cross-Encoder NLI (`cross-encoder/nli-MiniLM2-L6-H768`) weights once and caches them locally.
> `backend/app/main.py` automatically loads `.env` (`override=False`) at server startup (skipped during `pytest`), so edits to `LLM_ENABLED` or `OPENAI_API_KEY` take effect on server restart.

### 2. Start Frontend (`http://localhost:5173`)

```powershell
npm --prefix frontend run dev -- --port 5173
```

---

## Running Automated Tests & Quality Checks

```powershell
# Backend tests (no OpenAI key required)
pytest -v
ruff check backend tests research_cli.py
mypy backend

# Frontend checks
npm --prefix frontend run lint
npx --prefix frontend tsc -b --noEmit
npm --prefix frontend run build
npm --prefix frontend run test
```

