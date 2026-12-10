# Backend REST API Reference

All endpoints return standard envelopes:
- **Success**: `{ "data": <payload> }`
- **Error**: `{ "error": { "code": "<ERROR_CODE>", "message": "<human-readable detail>" } }`

Interactive OpenAPI documentation is available at `/docs` when running the FastAPI server.

---

## Ingestion & Documents

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/resumes/upload` | Multipart upload for `.pdf` (PyMuPDF + OCR fallback), `.docx`, or `.txt` resumes (`max 10 MB`); sanitizes filename and extracts `CandidateFact` records. |
| `POST` | `/api/resumes/manual` | Submit manual resume text (`1–50,000` chars) and extract facts. |
| `GET` | `/api/resumes/{id}` | Retrieve persisted `ResumeDocument`. |
| `GET` | `/api/resumes/versions/{version_id}/download?format=txt\|pdf` | Download an immutable `ResumeVersion` as UTF-8 `.txt` or ReportLab `.pdf`. |

---

## Candidates, Evidence & Job Descriptions

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/api/candidates/{candidate_id}/evidence` | List immutable & reviewed candidate facts with source spans. |
| `PATCH` | `/api/candidates/{candidate_id}/evidence/{fact_id}` | Update verification status (`Supported`, `Partially Supported`, `Unsupported`, `Needs Confirmation`). |
| `POST` | `/api/job-descriptions` | Parse JD into structured `JobRequirement` records and normalized canonical skills. |
| `GET` | `/api/job-descriptions/{id}` | Fetch parsed job description and requirements. |

---

## ATS Scoring & Analysis

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/analysis` | Compute hybrid ATS score (`skill_overlap * w1 + sbert_cosine * w2`), matched/missing skill lists, and create `ResumeVersion`; returns HTTP `502` on SBERT failure. |

---

## Counterfactual Recourse, Verification & Acceptance

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/recourse/generate` | Persist a `RecourseRun`, synthesize candidate edits, run `BoundedSubsetSearch`, and return `feasible`/`infeasible` edits plus search telemetry. |
| `POST` | `/api/recourse/{resume_version_id}/verify` | Run 4-step verification pipeline (`source_span_match`, `entity_check`, batched compound `nli_entailment`, optional `llm_advisory`), report model availability, and re-optimize if `Unsupported` edits were flagged. |
| `PATCH` | `/api/recourse/edits/{edit_id}/status` | Confirm (`Needs Confirmation -> Supported`) or reject (`Needs Confirmation -> Unsupported`) an edit. |
| `POST` | `/api/recourse/{resume_version_id}/accept` | Enforce strict policy (reject empty, duplicate, cross-run/version, `Unsupported`, unresolved `Needs Confirmation`, or un-overridden `Partially Supported`), atomically create new `ResumeVersion`, recalculate real ATS score, and log `ExperimentRun`. |
| `GET` | `/api/llm/status` | Report non-sensitive runtime LLM configuration (`enabled`, `provider`, `model`, `available`, `disclosure`). |
| `POST` | `/api/recourse/refine-wording` | Optional OpenAI truth-constrained wording refinement validated against supplied fact IDs and deterministic entity checks. |

---

## Experiments & Research Metrics

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/experiments` | Persist an append-only `ExperimentRun`. |
| `GET` | `/api/experiments` | Filterable, paginated list (`baseline_method`, dates, `threshold`, `model_name`). |
| `GET` | `/api/experiments/{id}` | Fetch full run details including token usage, cost USD, and duration. |
| `GET` | `/api/experiments/{id}/report` | Fetch full experiment report with all candidate edits (including rejected). |
| `POST` | `/api/experiments/run-baselines` | Run missing comparative baselines (`original_resume`, `heuristic_baseline`, and optionally genuine OpenAI `generic_llm` when `include_llm=true`). |

