# Verifiable Counterfactual Recourse for Resume–ATS Rejection

> A truth-constrained full-stack research system that finds the **smallest, evidence-grounded edits** required for a rejected resume to pass a simulated Applicant Tracking System (ATS) threshold — without hallucinating skills or fabricating experience.

---

## Research Question

> Can truth-constrained, minimal-edit counterfactual resume recommendations achieve a screening decision flip rate comparable to unconstrained LLM rewrites while producing **near-zero unsupported claims** and requiring **significantly smaller edits**?

---

## Key Capabilities

- **Multi-Format Resume Ingestion**: Extracts text and character spans from `.pdf` (PyMuPDF + `pytesseract` OCR fallback), `.docx` (`python-docx`), and plain text (`1–50,000` chars) with strict validation (`413` size limit, `415` MIME check, `422` extraction guards).
- **Traceable Evidence Bank & Actionable Review UI**: Extracts verifiable candidate claims (skills, roles, certifications, achievements) via spaCy NER + boundary-safe keyword matching, pairing every claim with contextual guidance explaining *how to verify* or why to mark it Supported / Unsupported, plus a one-click bulk verification menu (`Support All` / `Partially Support All` / `Unsupport All` / `Reset All`).
- **Diagnostic Simulated ATS Scoring**: Combines composite/multi-word Jaccard skill overlap (`C++`, `C#`, `CI/CD`, `Node.js`, `Machine Learning`, etc.) with Sentence-BERT (`all-MiniLM-L6-v2`) cosine similarity using configurable weights and pass thresholds, returning matched/missing JD keyword lists and a natural-language diagnostic summary.
- **Minimal-Cost Counterfactual Recourse & Optimizer**: Generates grounded edit candidates across 6 strategies (`normalize_terminology`, `rephrase`, `surface_qualification`, `reorder`, `reorganize_sections`, `remove_redundancy`) and runs `BoundedSubsetSearch` with minimality pruning over a 4-term edit cost objective (Levenshtein distance, changed statements, semantic drift, moved sections) under strict structural and fabrication invariants.
- **4-Step NLI Verification Pipeline**: Verifies every proposed edit via (1) canonical-aware source-span grounding, (2) spaCy NER unverified-entity detection, (3) batched Cross-Encoder NLI entailment scoring, and (4) deterministic priority decision rules (`Supported`, `Partially Supported`, `Needs Confirmation`, `Unsupported`).
- **Comparative Research & Export Suite**: Renders clean side-by-side diffs (`diff-match-patch`), exports immutable `.txt` and `reportlab` `.pdf` resume versions, automatically backfills `original_resume` and `generic_llm` comparison baselines, and tracks experiment runs across an interactive Recharts Research Dashboard and CLI (`research_cli.py`).
- **Dynamic Sample Preset Generator**: Built-in `New Sample Data` / `Old Sample` history switcher in the UI generates realistic resume–JD benchmarks across multiple engineering tracks while preserving the previous sample for side-by-side re-testing.

---

## Architecture & Data Flow

### System Pipeline

```mermaid
flowchart TB
    subgraph Client["Frontend (React + Vite + TanStack Query)"]
        UI1["ResumeJDInputScreen (+ Dynamic Samples & ATS Sliders)"]
        UI2["CandidateEvidenceReviewScreen (+ Action Guidance & Bulk Menu)"]
        UI3["ATSAnalysisScreen (+ Skill Diagnostics)"]
        UI4["CounterfactualRecommendationsScreen (+ Confirm/Reject)"]
        UI5["ComparisonScreen + ResearchDashboard"]
    end

    subgraph Extraction["Ingestion & Requirement Extraction"]
        ING["Ingestion Service (PDF/OCR, DOCX, Manual)"]
        EXT["Evidence Extractor (spaCy NER + Skill Rules)"]
        EVB["Evidence Bank (Immutable Claims)"]
        JDA["JD Analyzer (Canonical Skill Taxonomy)"]
    end

    subgraph Recourse["Scoring, Optimization & NLI Verification"]
        ATS["ATS Scorer (Jaccard Skill Overlap + SBERT)"]
        REC["Recourse Engine (6 Truth-Constrained Strategies)"]
        OPT["BoundedSubsetSearch Optimizer (Minimal Cost)"]
        VER["4-Step Verifier (Span + NER + Cross-Encoder NLI)"]
        EXP["Explanation & Export Services (.txt / .pdf)"]
        LOG["Experiment Logger & Baseline Simulator"]
    end

    UI1 --> ING
    ING --> EXT --> EVB --> UI2
    UI1 --> JDA
    UI2 --> UI3
    EVB --> ATS
    JDA --> ATS --> UI3
    UI3 --> REC --> OPT --> VER --> EXP --> UI4
    UI4 --> EXP --> UI5
    EXP --> LOG --> UI5
```

### End-to-End Request Lifecycle

```mermaid
sequenceDiagram
    actor User
    participant UI as React App
    participant API as FastAPI Router
    participant NLP as Scorer / Recourse / Verifier
    participant DB as SQLAlchemy DB

    User->>UI: Load New/Old Sample or Upload PDF/DOCX + JD
    UI->>API: POST /api/resumes/manual (or /upload) + POST /api/job-descriptions
    API->>NLP: Extract CandidateFacts & JobRequirements
    API->>DB: Persist ResumeDocument, CandidateFacts, JobRequirements
    API-->>UI: Return Resume IDs & Extracted Counts

    User->>UI: Review Evidence Bank (Support All / Edit Statuses)
    UI->>API: PATCH /api/candidates/{id}/evidence/{fact_id}
    UI->>API: POST /api/analysis (weights + threshold)
    API->>NLP: Compute Weighted Skill Overlap + SBERT Cosine
    API-->>UI: Return ScoreBreakdown (matched/missing skills, decision)

    User->>UI: Generate Counterfactual Recommendations
    UI->>API: POST /api/recourse/generate + POST /verify
    API->>NLP: Generate Edits -> Optimize Minimal Subset -> Batch NLI Verify
    API-->>UI: Return Feasible Edits, Costs, Projected Score & Reports

    User->>UI: Accept & Generate Revised Resume
    UI->>API: POST /api/recourse/{rv_id}/accept
    API->>DB: Save Immutable ResumeVersion + Log ExperimentRun & Baselines
    API-->>UI: Return Diff Comparison, Export Links (.txt/.pdf) & Dashboard Metrics
```

---

## Verification & Scoring Model

### 4-Step Verification Decision Tree

```mermaid
flowchart TD
    E["Proposed Edit + Linked CandidateFacts"] --> S1["Step 1: Canonical-Aware Source Span Check"]
    S1 --> S2["Step 2 & 3: spaCy NER Entities (Proposed vs Evidence)"]
    S2 --> S3["Step 4: Cross-Encoder NLI Entailment Score"]
    S3 --> D{"Rule (d): New unverified entity detected?"}
    D -- "Yes (Always checked first)" --> U["Unsupported"]
    D -- "No" --> A{"Rule (a): Span grounded AND NLI >= 0.50?"}
    A -- "Yes" --> SUP["Supported"]
    A -- "No" --> B{"Rule (b): Span grounded AND NLI < 0.50?"}
    B -- "Yes" --> PS["Partially Supported"]
    B -- "No" --> NC["Needs Confirmation"]
```

### Mathematical Formulations

- **Simulated ATS Score**:

  $$\text{Score}_{\text{ATS}}(R, J) = w_{\text{skill}} \cdot \frac{|T_R \cap T_J|}{|T_R \cup T_J|} + w_{\text{sbert}} \cdot \cos\bigl(\mathbf{e}(R), \mathbf{e}(J)\bigr)$$

  where $w_{\text{skill}} + w_{\text{sbert}} = 1.0$, $T_R, T_J$ are extracted composite/canonical technical token sets, and $\mathbf{e}(\cdot)$ is the `all-MiniLM-L6-v2` SBERT embedding. Decision is `pass` iff $\text{Score}_{\text{ATS}} \ge \tau$.

- **Composite Edit Cost** (minimized by `BoundedSubsetSearch`):

  $$C(e) = w_1 \cdot \text{norm\_Levenshtein}(o, p) + w_2 \cdot \frac{N_{\text{changed}}}{N_{\text{stmts}}} + w_3 \cdot \bigl(1 - \cos(\mathbf{e}(o), \mathbf{e}(p))\bigr) + w_4 \cdot \frac{N_{\text{moved}}}{N_{\text{sections}}}$$

  Default weights: $w_1 = w_2 = w_3 = w_4 = 0.25$. Fabrication and structural section/contact invariants are never relaxed.

---

## Database Schema

```mermaid
erDiagram
    RESUME_DOCUMENTS ||--o{ CANDIDATE_FACTS : contains
    RESUME_DOCUMENTS ||--o{ RESUME_VERSIONS : versions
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
| **NLP & ML Inference** | `sentence-transformers` (SBERT `all-MiniLM-L6-v2` + Cross-Encoder NLI), `spacy` (`en_core_web_sm`), PyTorch |
| **Document Parsing & Export** | PyMuPDF (`pymupdf`), `python-docx`, `pytesseract`, `reportlab` |
| **QA & Tooling** | `pytest`, `hypothesis`, `httpx`, `ruff`, `mypy` (strict), Vitest, MSW, Testing Library, ESLint |

---

## Project Tree Structure

```text
Verifiable-Counterfactual-Recourse-for-Resume-ATS-Rejection/
├── alembic/
│   ├── env.py                                 # Alembic runtime environment
│   └── versions/0001_initial_schema.py        # Initial relational schema migration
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
│   │   ├── proposed_edit.py                   # Atomic edits + evidence/requirement junctions
│   │   └── experiment_run.py                  # Append-only evaluation & baseline runs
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
│       ├── ml_models.py                       # Lazy registries & thread-safe LRU caches
│       ├── ingestion_service.py               # PDF/OCR, DOCX & manual text ingestion
│       ├── evidence_extractor.py              # spaCy NER + skill/fact extraction
│       ├── evidence_bank.py                   # Candidate evidence CRUD & status updates
│       ├── jd_analyzer.py                     # Requirement extraction & canonical SKILL_CANON
│       ├── ats_scorer.py                      # Weighted Skill Overlap + SBERT ATS scorer
│       ├── recourse_engine.py                 # 6 truth-constrained edit strategies
│       ├── optimizer.py                       # BoundedSubsetSearch + minimality pruning
│       ├── verifier.py                        # 4-step span, NER & batched NLI verifier
│       ├── explanation_service.py             # Dynamic edit cards & aggregate metrics
│       ├── export_service.py                  # Revision renderer + .txt / reportlab .pdf export
│       ├── baseline_service.py                # original_resume & generic_llm baseline simulator
│       └── experiment_logger.py               # Append-only ExperimentRun logging & reports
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
│   ├── unit/                                  # 12 service unit test suites
│   ├── integration/                           # 6 API & database constraint integration suites
│   └── e2e/test_full_workflow.py              # End-to-end backend pipeline test
├── research_cli.py                            # CLI runner (`run` and `compare`)
├── pyproject.toml                             # Dependencies, Ruff & strict Mypy config
├── README.md
└── CONTRIBUTING.md
```

---

## Team & Ownership

The project is divided equally across all six team members:

| Member | Role | Work Owned |
|---|---|---|
| **Varun** | **Platform & Recourse Engine** | FastAPI setup, DB models & migrations (`alembic/`), shared ML model caching (`ml_models.py`), 6-strategy counterfactual edit generation (`recourse_engine.py`), and recourse generation tests |
| **Vaishnavi** | **ATS Scoring & Verification** | Weighted Skill Overlap + SBERT ATS scorer (`ats_scorer.py`), 4-step NLI + NER verifier (`verifier.py`), `/api/analysis` endpoint, ATS Analysis UI with skill diagnostics, and scoring/verification tests |
| **Vipul** | **Ingestion, Extraction & Input UI** | PDF/DOCX/manual ingestion with OCR fallback (`ingestion_service.py`), NER evidence extraction (`evidence_extractor.py`), experiment logging (`experiment_logger.py`), Input UI + dynamic New/Old Sample generator, and ingestion/input tests |
| **Dhruv** | **JD Analysis & Evidence Review** | Canonical job requirement analyzer (`jd_analyzer.py`), Evidence Bank API & claim management (`evidence_bank.py`), actionable evidence guidance (`evidenceGuidance.ts`), Candidate Evidence Review UI with bulk controls, and JD/evidence tests |
| **Yash** | **Optimizer, Explanations & App Shell** | Bounded subset optimizer & edit-cost minimization (`optimizer.py`), dynamic explanation cards & confirm/reject logic (`explanation_service.py`), React routing/shell/API layer, Recommendations UI, and optimizer/UI tests |
| **Shahin** | **Export, Baselines & Research Suite** | Immutable `.txt`/PDF resume export (`export_service.py`), `original_resume` & `generic_llm` baseline comparison engine (`baseline_service.py`), Comparison & Research Dashboard UIs, Research CLI (`research_cli.py`), and E2E workflow tests |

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
| **Recourse & Verification** | `POST /api/recourse/generate`, `POST /api/recourse/{resume_version_id}/verify`, `PATCH /api/recourse/edits/{edit_id}/status`, `POST /api/recourse/{resume_version_id}/accept` |
| **Experiments & Baselines** | `POST /api/experiments`, `GET /api/experiments`, `GET /api/experiments/{run_id}`, `GET /api/experiments/{run_id}/report`, `POST /api/experiments/run-baselines` |

---

## Quick Start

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

# Run baseline comparisons (original_resume or generic_llm)
python research_cli.py run \
  --config experiments/config_001.yaml \
  --resume path/to/resume.pdf \
  --jd path/to/jd.txt \
  --baseline generic_llm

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
mypy backend/ tests/ research_cli.py alembic/env.py alembic/versions/0001_initial_schema.py

# Frontend tests, lint, typecheck & production build (from /frontend)
npx vitest run
npm run lint
npx tsc -b --noEmit
npm run build
```

---

## Disclaimer

This system uses a **simulated** ATS scoring model. Clearing the simulated threshold does **not** guarantee an interview or hiring outcome with any employer; the scorer serves strictly as a reproducible research proxy.
