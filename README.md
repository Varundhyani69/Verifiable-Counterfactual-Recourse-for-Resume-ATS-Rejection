# Verifiable Counterfactual Recourse for Resume–ATS Rejection

> A truth-constrained full-stack research system that finds the **smallest, evidence-grounded edits** required for a rejected resume to pass a simulated Applicant Tracking System (ATS) threshold — without hallucinating skills or fabricating experience.

---

## Research Question

> Can truth-constrained, minimal-edit counterfactual resume recommendations achieve a screening decision flip rate comparable to unconstrained LLM rewrites while producing **near-zero unsupported claims** and requiring **significantly smaller edits**?

---

## Key Capabilities

- **Multi-Format Resume Ingestion**: Extracts text and character spans from `.pdf` (PyMuPDF + `pytesseract` OCR fallback), `.docx` (`python-docx`), `.txt` plain text uploads, and manual entry (`1–50,000` chars) with sanitized filenames and strict validation (`413` size limit, `415` MIME check, `422` extraction guards).
- **Traceable Evidence Bank & Actionable Review UI**: Extracts verifiable candidate claims via spaCy NER + boundary-safe matching, pairing each claim with actionable review guidance and bulk verification controls.
- **Diagnostic Simulated ATS Scoring (Hybrid + Chunked SBERT)**: Combines composite/multi-word Jaccard skill overlap (`C`, `C++`, `C#`, `CI/CD`, `Node.js`, `REST API`, `Data Science`, `Power BI`, etc.) with chunked `all-MiniLM-L6-v2` Sentence-BERT cosine similarity across long documents so late resume sections are never lost to truncation, returning clear HTTP `502` failures instead of silent formula downgrades.
- **Minimal-Cost Counterfactual Recourse & Isolated Optimizer**: Generates grounded edit candidates across 6 strategies inside isolated `RecourseRun` database transactions (`0002` migration), running `BoundedSubsetSearch` over a 4-term composite edit cost while enforcing strict all-fact evidence grounding, phone + email + section preservation, and duplicate-heading prevention.
- **4-Step Source/NER/NLI Verification & Strict Acceptance Policy**: Verifies edits via (1) candidate-owned immutable `ResumeDocument` source-span provenance, (2) labeled spaCy NER + numeric metric/year/team-size/certification detection, (3) compound-claim batched Cross-Encoder NLI (`cross-encoder/nli-MiniLM2-L6-H768`) with explicit model-unavailability reporting, and (4) non-overriding advisory checks. Strict backend acceptance rejects `Unsupported`, unresolved `Needs Confirmation`, empty, duplicate, and cross-run/cross-version IDs.
- **Genuine Optional OpenAI Integration & Local AI Mode**: Runs **100% locally without any paid API key** (`LLM_ENABLED=false`). When configured later in `.env` (`LLM_ENABLED=true`, `OPENAI_API_KEY`), enables genuine OpenAI `generic_llm` baseline comparisons (strictly separated from `heuristic_baseline`), truth-constrained wording refinement (`POST /api/recourse/refine-wording`), personalized explanations, and advisory notes—with PII redaction and prompt-injection delimiters.
- **Comparative Research & Export Suite**: Renders inline `diff-match-patch` comparisons, exports UTF-8 `.txt` and Unicode-safe multi-page `reportlab` `.pdf` resume versions after atomic ATS recalculation, tracks token/cost/duration telemetry on persisted `ExperimentRun` records, and visualizes all 4 methods (`original_resume`, `heuristic_baseline`, `generic_llm`, `proposed`) cleanly in the Recharts Research Dashboard and CLI (`research_cli.py`).
- **Dynamic Sample Preset Generator**: Built-in `New Sample Data` / `Old Sample` history switcher generates realistic resume–JD benchmarks while preserving previous samples for side-by-side re-testing.

---

## Detailed Documentation

- [**ARCHITECTURE.md**](ARCHITECTURE.md) — End-to-end data flow, service boundaries, and system invariants
- [**API_REFERENCE.md**](API_REFERENCE.md) — REST endpoints, envelopes, and error codes
- [**SETUP.md**](SETUP.md) — Windows (`setup_windows.ps1`) and Linux setup, migrations, and dev commands
- [**LLM_INTEGRATION.md**](LLM_INTEGRATION.md) — Local AI mode vs. OpenAI-enabled mode, PII redaction, and mocked testing
- [**RESEARCH_METHODOLOGY.md**](RESEARCH_METHODOLOGY.md) — ATS/cost formulas, baseline definitions, and Research CLI

---

## Architecture & Data Flow

### System Pipeline

```mermaid
flowchart TB
    subgraph Client ["Frontend UI - React and Vite"]
        UI1["ResumeJDInputScreen - Uploads, Samples, Sliders & AI Mode"]
        UI2["CandidateEvidenceReviewScreen - Hints and Bulk Menu"]
        UI3["ATSAnalysisScreen - Score and Skill Diagnostics"]
        UI4["CounterfactualRecommendationsScreen - Select, Confirm/Reject & Safety Guards"]
        UI5["ComparisonScreen and ResearchDashboard"]
    end

    subgraph Extraction ["Ingestion and JD Extraction"]
        ING["Ingestion Service - PDF, OCR, DOCX, Manual"]
        EXT["Evidence Extractor - spaCy NER and Skill Rules"]
        EVB["Evidence Bank - Immutable Claims"]
        JDA["JD Analyzer - Canonical Skill Map"]
    end

    subgraph Recourse ["Scoring, Optimization and NLI Verification"]
        ATS["ATS Scorer - Skill Overlap and SBERT"]
        REC["Recourse Engine - 6 Grounded Strategies"]
        OPT["BoundedSubsetSearch Optimizer"]
        VER["4-Step Verifier - Span, NER and NLI"]
        EXP["Explanation and Export Services"]
        LOG["Experiment Logger and Baselines"]
    end

    UI1 --> ING
    ING --> EXT
    EXT --> EVB
    EVB --> UI2
    UI1 --> JDA
    UI2 --> UI3
    EVB --> ATS
    JDA --> ATS
    ATS --> UI3
    UI3 --> REC
    REC --> OPT
    OPT --> VER
    VER --> EXP
    EXP --> UI4
    UI4 --> UI5
    EXP --> LOG
    LOG --> UI5
```

### End-to-End Request Lifecycle

```mermaid
sequenceDiagram
    actor User
    participant UI as React App
    participant API as FastAPI Router
    participant NLP as Scorer and Verifier
    participant DB as SQLAlchemy DB

    User->>UI: Load New or Old Sample or Upload Resume and JD
    UI->>API: POST resume endpoint and POST job-descriptions
    API->>NLP: Extract CandidateFacts and JobRequirements
    API->>DB: Persist ResumeDocument, Facts and Requirements
    API-->>UI: Return Resume IDs and Extracted Counts

    User->>UI: Review Evidence Bank and Support Controls
    UI->>API: PATCH evidence fact statuses
    UI->>API: POST analysis with weights and threshold
    API->>NLP: Compute Weighted Skill Overlap and SBERT Cosine
    API-->>UI: Return ScoreBreakdown and matched or missing skills

    User->>UI: Generate Counterfactual Recommendations
    UI->>API: POST recourse generate and verify
    API->>NLP: Generate Edits, Optimize Minimal Subset, Verify NLI
    API-->>UI: Return Feasible Edits, Costs, Projected Score and Rationale

    User->>UI: Accept and Generate Revised Resume
    UI->>API: POST recourse accept
    API->>DB: Save Immutable ResumeVersion and Log ExperimentRun
    API-->>UI: Return Diff Comparison, Downloads and Dashboard Metrics
```

---

## Verification & Scoring Model

### 4-Step Verification Decision Tree

```mermaid
flowchart TD
    E["Proposed Edit and Linked CandidateFacts"] --> S1["Step 1: Canonical Source Span Check"]
    S1 --> S2["Steps 2 and 3: spaCy NER Entity Comparison"]
    S2 --> S3["Step 4: Cross-Encoder NLI Entailment"]
    S3 --> D{"Rule d: Unverified new entity detected?"}
    D -->|"Yes"| U["Unsupported"]
    D -->|"No"| A{"Rule a: Span grounded and NLI at least 0.50?"}
    A -->|"Yes"| SUP["Supported"]
    A -->|"No"| B{"Rule b: Span grounded and NLI below 0.50?"}
    B -->|"Yes"| PS["Partially Supported"]
    B -->|"No"| NC["Needs Confirmation"]
```

### Mathematical Formulations

**Simulated ATS Score** (`decision` is `pass` iff score meets or exceeds threshold $\tau$):

$$
\text{Score}_{\text{ATS}}(R, J) = w_{\text{skill}} \cdot \frac{|T_R \cap T_J|}{|T_R \cup T_J|} + w_{\text{sbert}} \cdot \cos\bigl(\mathbf{e}(R), \mathbf{e}(J)\bigr)
$$

where $w_{\text{skill}} + w_{\text{sbert}} = 1.0$, $T_R, T_J$ are extracted technical token sets, and $\mathbf{e}(\cdot)$ is the `all-MiniLM-L6-v2` SBERT embedding.

**Composite Edit Cost** (minimized by `BoundedSubsetSearch`):

$$
C(e) = w_1 \cdot \text{norm\_Levenshtein}(o, p) + w_2 \cdot \frac{N_{\text{changed}}}{N_{\text{stmts}}} + w_3 \cdot \bigl(1 - \cos(\mathbf{e}(o), \mathbf{e}(p))\bigr) + w_4 \cdot \frac{N_{\text{moved}}}{N_{\text{sections}}}
$$

Default weights: $w_1 = w_2 = w_3 = w_4 = 0.25$. Fabrication and structural invariants are never relaxed.

---

## Database Schema

```mermaid
erDiagram
    RESUME_DOCUMENTS ||--o{ CANDIDATE_FACTS : contains
    RESUME_DOCUMENTS ||--o{ RESUME_VERSIONS : versions
    RESUME_VERSIONS ||--o{ RECOURSE_RUNS : runs
    JOB_DESCRIPTIONS ||--o{ RECOURSE_RUNS : benchmarks
    RECOURSE_RUNS ||--o{ PROPOSED_EDITS : isolates
    RESUME_VERSIONS ||--o{ PROPOSED_EDITS : proposes
    JOB_DESCRIPTIONS ||--o{ JOB_REQUIREMENTS : extracts
    PROPOSED_EDITS }o--o{ CANDIDATE_FACTS : grounded_by
    PROPOSED_EDITS }o--o{ JOB_REQUIREMENTS : addresses
    RESUME_DOCUMENTS ||--o{ EXPERIMENT_RUNS : evaluated_in
    JOB_DESCRIPTIONS ||--o{ EXPERIMENT_RUNS : benchmarked_on
    EXPERIMENT_RUNS }o--o{ PROPOSED_EDITS : records
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 18 (`18.3.1`), Vite 8, TypeScript, TanStack Query v5, React Router v6, Recharts, `diff-match-patch` |
| **Backend** | Python 3.11+, FastAPI (`0.111.0`), Pydantic v2 (`2.7.1`), Uvicorn |
| **Database & Migrations** | PostgreSQL / SQLite (dev), SQLAlchemy 2 (`2.0.30`), Alembic (`1.13.1`) |
| **NLP & ML Inference** | `sentence-transformers` (chunked SBERT `all-MiniLM-L6-v2` + Cross-Encoder NLI), `spacy` (`en_core_web_sm`), PyTorch |
| **Optional Generative LLM** | Official `openai` SDK (`>=1.30.0`, Pydantic-validated structured outputs), `python-dotenv` (runtime `.env` loading) |
| **Document Parsing & Export** | PyMuPDF (`pymupdf`), `python-docx`, `pytesseract`, `reportlab` |
| **QA & Tooling** | `pytest`, `hypothesis`, `httpx`, `ruff`, `mypy` (strict), Vitest, MSW, Testing Library, ESLint |

---

## Project Tree Structure

```text
Verifiable-Counterfactual-Recourse-for-Resume-ATS-Rejection/
├── alembic/
│   ├── env.py                                 # Alembic runtime environment
│   └── versions/
│       ├── 0001_initial_schema.py             # Initial relational schema migration
│       └── 0002_recourse_runs_and_llm_telemetry.py # RecourseRun isolation + token/cost telemetry
├── backend/app/
│   ├── main.py                                # FastAPI app, CORS & uniform response envelopes
│   ├── database.py                            # Engine, SessionLocal & get_db dependency
│   ├── exceptions.py                          # Domain AppError hierarchy (404, 413, 415, 422, 502)
│   ├── response.py                            # Standardized {data} / {error} JSON helpers
│   ├── models/
│   │   ├── enums.py                           # ClaimType, VerificationStatus, EditType, BaselineMethod
│   │   ├── mixins.py                          # GUID, UUIDPrimaryKeyMixin, TimestampMixin, AppendOnlyMixin
│   │   ├── resume_document.py                 # Uploaded/manual resume + char spans
│   │   ├── resume_version.py                  # Scored immutable resume snapshots
│   │   ├── candidate_fact.py                  # Extracted evidence claims + immutable original text
│   │   ├── job_description.py                 # Raw job description storage
│   │   ├── job_requirement.py                 # Extracted skills, importance & spans
│   │   ├── recourse_run.py                    # Isolated persisted optimization & verification runs
│   │   ├── proposed_edit.py                   # Atomic edits + run/evidence/requirement links
│   │   └── experiment_run.py                  # Append-only evaluation & LLM/baseline telemetry runs
│   ├── schemas/                               # Pydantic v2 validation & API response models
│   │   ├── ingestion.py
│   │   ├── evidence.py
│   │   ├── job_description.py
│   │   ├── analysis.py
│   │   ├── recourse.py
│   │   └── experiment.py
│   ├── routers/                               # FastAPI REST route handlers
│   │   ├── resumes.py
│   │   ├── job_descriptions.py
│   │   ├── candidates.py
│   │   ├── analysis.py
│   │   ├── recourse.py
│   │   └── experiments.py
│   └── services/                              # Core business logic & ML/NLP engines
│       ├── ml_models.py                       # Lazy registries, chunked SBERT encoder & NLI batching
│       ├── llm_service.py                     # Optional OpenAI SDK provider, PII scrubbing & prompts
│       ├── ingestion_service.py               # PDF/OCR, DOCX, TXT & manual ingestion
│       ├── evidence_extractor.py              # spaCy NER + skill/fact extraction
│       ├── evidence_bank.py                   # Candidate evidence CRUD & status updates
│       ├── jd_analyzer.py                     # Requirement extraction & canonical SKILL_CANON
│       ├── ats_scorer.py                      # Weighted Skill Overlap + chunked SBERT ATS scorer
│       ├── recourse_engine.py                 # 6 truth-constrained edit strategies
│       ├── optimizer.py                       # BoundedSubsetSearch + minimality & contact/evidence guards
│       ├── verifier.py                        # 4-step provenance, NER/metric/date & compound NLI verifier
│       ├── explanation_service.py             # Dynamic/LLM-enhanced edit cards & confirm/reject state
│       ├── export_service.py                  # Shared edit renderer + .txt / Unicode-safe .pdf export
│       ├── baseline_service.py                # original_resume, heuristic_baseline & OpenAI generic_llm
│       └── experiment_logger.py               # Append-only ExperimentRun logging & reports
├── setup_windows.ps1                          # One-step Windows PowerShell setup script
├── experiments/
│   ├── config_001.yaml                        # Default equal-weight experiment config
│   └── config_002.yaml                        # Alternate hyperparameter experiment config
├── frontend/src/
│   ├── App.tsx & AppShell.tsx                 # Top-level routes & navigation shell
│   ├── SessionGuard.tsx & session.tsx         # Workflow state provider & route guards
│   ├── api/                                   # Typed REST API client wrappers
│   ├── components/                            # ExplanationCard, ErrorBanner, LoadingSpinner
│   ├── mocks/                                 # MSW handlers & test server
│   ├── types/                                 # Shared TypeScript interfaces
│   ├── utils/
│   │   ├── evidenceGuidance.ts                # Actionable verification advice per fact
│   │   └── sampleGenerator.ts                 # Dynamic New/Old sample resume+JD generator
│   └── screens/
│       ├── ResumeJDInputScreen.tsx            # Input, ATS sliders & sample preset controls
│       ├── CandidateEvidenceReviewScreen.tsx  # Evidence table, hints & bulk status switcher
│       ├── ATSAnalysisScreen.tsx              # Score gauge, weights & matched/missing pills
│       ├── CounterfactualRecommendationsScreen.tsx # Edit cards, confirm/reject & accept flow
│       ├── ComparisonScreen.tsx               # Side-by-side diff & .txt/.pdf downloads
│       ├── ResearchDashboard.tsx              # Baseline comparison charts & run history
│       └── __tests__/                         # Screen component Vitest suites
├── tests/
│   ├── unit/                                  # 13 service unit test suites (incl. mocked OpenAI suite)
│   ├── integration/                           # 6 API & database constraint integration suites
│   └── e2e/test_full_workflow.py              # End-to-end backend pipeline test
├── experiments/
│   ├── config_001.yaml                        # Default equal-weight experiment config
│   └── config_002.yaml                        # Alternate hyperparameter experiment config
├── .env.example                               # Safe environment template (LLM_ENABLED=false default)
├── research_cli.py                            # CLI runner (`run` and `compare`)
├── setup_windows.ps1                          # One-step Windows PowerShell setup script
├── pyproject.toml                             # Dependencies, Ruff & strict Mypy config
├── README.md
├── CONTRIBUTING.md
├── ARCHITECTURE.md
├── API_REFERENCE.md
├── SETUP.md
├── LLM_INTEGRATION.md
└── RESEARCH_METHODOLOGY.md
```

---

## Team & Ownership

The project is divided equally across all six team members:

| Member | Role | Work Owned |
|---|---|---|
| **Varun** | **Platform & Recourse Engine** | FastAPI setup (auto `.env` startup loader), DB models, `0001`+`0002` migrations (`RecourseRun` isolation), shared chunked ML caching (`ml_models.py`), `recourse_engine.py`, and optional `llm_service.py` |
| **Yash** | **ATS Scoring & Verification** | Weighted Skill Overlap + chunked SBERT ATS scorer (`ats_scorer.py`), 4-step provenance/NER/metric/NLI verifier (`verifier.py`), `/api/analysis`, ATS Analysis UI diagnostics, and scoring/verification tests |
| **Vipul** | **Ingestion, Extraction & Input UI** | PDF/DOCX/TXT/manual ingestion with filename sanitization & OCR fallback (`ingestion_service.py`), NER evidence extraction (`evidence_extractor.py`), telemetry `experiment_logger.py`, Input UI + New/Old Sample generator, and ingestion tests |
| **Dhruv** | **JD Analysis & Evidence Review** | Canonical job requirement analyzer (`jd_analyzer.py`), Evidence Bank API & claim management (`evidence_bank.py`), actionable evidence guidance (`evidenceGuidance.ts`), Candidate Evidence Review UI with bulk controls, and JD/evidence tests |
| **Vaishnavi** | **Optimizer, Explanations & App Shell** | Bounded subset optimizer with strict phone/section/evidence invariants (`optimizer.py`), dynamic/LLM explanations & confirm/reject logic (`explanation_service.py`), React routing/shell/API layer, Recommendations UI (select/deselect & error-safe accept), and optimizer/UI tests |
| **Shahin** | **Export, Baselines & Research Suite** | Immutable `.txt`/Unicode-safe `.pdf` export (`export_service.py`), separated `original_resume`, `heuristic_baseline` & genuine OpenAI `generic_llm` baselines (`baseline_service.py`), Comparison & Research Dashboard UIs, `research_cli.py`, and E2E tests |

See [CONTRIBUTING.md](CONTRIBUTING.md) for branch conventions and PR guidelines.

---

## API Overview

Interactive Swagger docs are served at `http://127.0.0.1:8000/docs` while running locally. All endpoints return a uniform `{ "data": ... }` / `{ "error": { "code", "message" } }` envelope.

| Group | Endpoints |
|---|---|
| **Health** | `GET /health` |
| **Resumes & Export** | `POST /api/resumes/upload`, `POST /api/resumes/manual`, `GET /api/resumes/{resume_id}`, `GET /api/resumes/versions/{version_id}/download?format=txt\|pdf` |
| **Job Descriptions** | `POST /api/job-descriptions`, `GET /api/job-descriptions/{jd_id}` |
| **Evidence Bank** | `GET /api/candidates/{candidate_id}/evidence`, `PATCH /api/candidates/{candidate_id}/evidence/{fact_id}` |
| **ATS Analysis** | `POST /api/analysis` |
| **Recourse & Verification** | `POST /api/recourse/generate`, `POST /api/recourse/{resume_version_id}/verify`, `PATCH /api/recourse/edits/{edit_id}/status`, `POST /api/recourse/{resume_version_id}/accept`, `POST /api/recourse/refine-wording` |
| **Optional LLM Status** | `GET /api/llm/status` |
| **Experiments & Baselines** | `POST /api/experiments`, `GET /api/experiments`, `GET /api/experiments/{run_id}`, `GET /api/experiments/{run_id}/report`, `POST /api/experiments/run-baselines` |

---

## Quick Start

### Automated Windows Setup (Local AI Mode default)

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\setup_windows.ps1
```

See [**SETUP.md**](SETUP.md) for complete step-by-step **Windows** and **Linux** manual setup commands, optional **OpenAI** `.env` activation, and Tesseract OCR setup.

### 1. Backend Setup

```bash
# Install Python dependencies with dev tools
pip install -e ".[dev]"

# Configure environment variables
cp .env.example .env
# Edit .env to set DATABASE_URL (PostgreSQL or SQLite) and UPLOAD_DIR

# Download spaCy English model
python -m spacy download en_core_web_sm

# Apply Alembic migrations
alembic upgrade head

# Start the FastAPI server
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Frontend Setup

```bash
cd frontend
npm install
npm run dev -- --port 5173
```

Open `http://localhost:5173/` in your browser (Vite proxies `/api` requests to the FastAPI backend on port `8000`).

---

## Research CLI

Run single reproducible experiments or aggregate cross-baseline comparisons directly through the service layer:

```bash
# Run proposed truth-constrained recourse pipeline
python research_cli.py run \
  --config experiments/config_001.yaml \
  --resume path/to/resume.pdf \
  --jd path/to/jd.txt \
  --baseline proposed \
  --seed 42

# Run baseline comparisons (original_resume, heuristic_baseline, or OpenAI generic_llm)
python research_cli.py run \
  --config experiments/config_001.yaml \
  --resume path/to/resume.pdf \
  --jd path/to/jd.txt \
  --baseline heuristic_baseline

# Compare logged runs into a summary JSON report
python research_cli.py compare \
  --run-ids <uuid1> <uuid2> <uuid3> \
  --output experiments/comparison_001.json
```

---

## Testing, Linting & Type Checking

```bash
# Backend unit, integration & E2E tests
pytest tests/ --cov=backend --cov-report=term-missing

# Backend lint & strict type checks
ruff check backend/ tests/ research_cli.py alembic/
mypy backend/

# Frontend tests, lint, typecheck & production build (from /frontend)
npm test
npm run lint
npx tsc -b --noEmit
npm run build
```

---

## Known Limitations & Security Disclosure

- **Simulated ATS Proxy**: Scores combine Jaccard keyword overlap and SBERT semantic similarity and do not represent proprietary employer hiring algorithms or guarantee interview outcomes.
- **No Built-In Multi-Tenant Auth**: The current prototype uses client-generated `candidate_id` UUIDs rather than full login/RBAC authentication and assumes single-user local or research deployment. Do not expose unauthenticated on the public internet without adding auth/TLS/rate-limiting middleware.
- **Bounded Search Scope**: `BoundedSubsetSearch` enforces `max_subset_size` and evaluation budgets (`max_sbert_evals`) for interactive responsiveness and therefore reports `is_globally_optimal=false` whenever pruning or greedy fallback applies.
- **Disclaimer**: This system is a research prototype. Clearing the simulated ATS threshold does **not** guarantee an interview or hiring outcome with any employer.
