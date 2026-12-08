# Contributing Guide

> Pull requests target `integration` (or `main` when approved). Keep changes scoped to your module slice, verified with tests and type checks before opening a PR.

---

## Branch Naming & Area Ownership

Create branches using `<your-name>/<task-slug>` aligned with our equal project ownership:

| Member | Role | Example Branches |
|---|---|---|
| **Varun** | **Platform & Recourse Engine** | `varun/db-schema` · `varun/ml-models` · `varun/recourse-engine` |
| **Vaishnavi** | **ATS Scoring & Verification** | `vaishnavi/ats-scorer` · `vaishnavi/verifier` · `vaishnavi/analysis-ui` |
| **Vipul** | **Ingestion, Extraction & Input UI** | `vipul/ingestion-service` · `vipul/evidence-extractor` · `vipul/input-ui` |
| **Dhruv** | **JD Analysis & Evidence Review** | `dhruv/jd-analyzer` · `dhruv/evidence-bank` · `dhruv/evidence-ui` |
| **Yash** | **Optimizer, Explanations & App Shell** | `yash/optimizer` · `yash/explanations` · `yash/recommendations-ui` |
| **Shahin** | **Export, Baselines & Research Suite** | `shahin/export-service` · `shahin/baselines-cli` · `shahin/dashboard-e2e` |

---

## Development Workflow

```bash
# 1. Sync with latest integration branch
git checkout integration
git pull origin integration

# 2. Create a feature branch
git checkout -b <your-name>/<task-slug>

# 3. Run backend checks & tests
pytest tests/ -q
ruff check backend/ tests/ research_cli.py alembic/
mypy backend/ tests/ research_cli.py alembic/env.py alembic/versions/0001_initial_schema.py

# 4. Run frontend checks & tests (inside /frontend)
npx vitest run
npm run lint
npx tsc -b --noEmit
npm run build

# 5. Rebase cleanly and push
git fetch origin
git rebase origin/integration
git push -u origin <your-name>/<task-slug>
```

---

## Pull Request Template

Include all four sections in every PR description:

```markdown
## Summary
<!-- What changed and why -->

## Scope / Module
<!-- Which service, router, schema, UI screen, or test suite this touches -->

## Verification Run
<!-- Paste actual command outputs: pytest, ruff, mypy, vitest, eslint, tsc, build -->

## Downstream Notes
<!-- Note any API, schema, or UI contract changes affecting teammates -->
```

---

## Merge Rules & Definition of Done

1. Rebase onto the target branch cleanly with zero unresolved conflicts.
2. Keep at least one teammate review approval before merging into `integration` or `main`.
3. A task is complete only when all items pass:
   - [ ] Implementation matches service, schema, and UI contracts
   - [ ] Unit, integration, and/or UI tests added and passing (`pytest` / `npx vitest run`)
   - [ ] Backend lint and strict typing pass (`ruff check` + `mypy`)
   - [ ] Frontend lint, typecheck, and Vite production build pass (`npm run lint` + `tsc -b --noEmit` + `npm run build`)
   - [ ] No `.env`, credentials, or temporary cache artifacts are committed

---

## Module Architecture & Build Order

Each team member owns an end-to-end vertical slice across backend, API, UI, and tests:

1. **Foundation & Recourse (`Varun`)**: FastAPI app, SQLAlchemy models/migrations, `ml_models.py`, and `recourse_engine.py`
2. **Ingestion & Input (`Vipul`)**: PDF/DOCX/manual ingestion, OCR fallback, NER evidence extraction, experiment logging, and Input UI + dynamic sample generator
3. **JD & Evidence Review (`Dhruv`)**: Requirement analyzer, Evidence Bank API, verification guidance hints, and Evidence Review UI
4. **Scoring & Verification (`Vaishnavi`)**: Weighted Skill Overlap + SBERT ATS scorer, 4-step NLI verifier, `/api/analysis`, and ATS Analysis UI
5. **Optimization & Explanations (`Yash`)**: Bounded subset optimizer, dynamic explanation cards, app routing/shell/API layer, and Recommendations UI
6. **Export, Baselines & Evaluation (`Shahin`)**: `.txt`/PDF export renderer, baseline simulation (`original_resume` / `generic_llm`), Comparison & Research Dashboard UIs, `research_cli.py`, and E2E tests

---

## Local Environment Setup

```bash
# Clone and install backend + dev tools
git clone <repo-url>
cd Verifiable-Counterfactual-Recourse-for-Resume-ATS-Rejection
pip install -e ".[dev]"

# Configure environment
cp .env.example .env

# Download spaCy model & apply migrations
python -m spacy download en_core_web_sm
alembic upgrade head

# Start FastAPI backend
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload

# In a second terminal, install & start Vite frontend
cd frontend
npm install
npm run dev -- --port 5173
```

---

## Secrets Policy

- **Never commit `.env`, API keys, database passwords, or generated SQLite databases containing private data.**
- Use `.env.example` for template keys only.
- If a secret is accidentally committed, rotate it immediately and clean it from commit history before pushing.
