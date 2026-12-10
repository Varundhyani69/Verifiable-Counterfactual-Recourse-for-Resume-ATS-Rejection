# System Architecture

**Verifiable Counterfactual Recourse for Resume ATS Rejection** is a full-stack AI career optimization and research platform composed of a React + TypeScript frontend (`frontend/`), a FastAPI + SQLAlchemy + Alembic backend (`backend/app/`), local HuggingFace + spaCy ML models, and an optional OpenAI provider layer.

---

## High-Level Data Flow

```text
Candidate Input (PDF/DOCX/TXT/Manual) + Job Description
   │
   ├─► Ingestion Service (PyMuPDF + Tesseract OCR + python-docx + sanitized filenames)
   │      └─► Evidence Extractor (spaCy NER + rule patterns) ─► Evidence Bank (immutable original claims)
   │
   ├─► JD Analyzer (requirement decomposition + canonical skill taxonomy)
   │
   ├─► ATS Scorer (Hybrid Jaccard Skill Overlap + Chunked SBERT Cosine Similarity)
   │
   ├─► Recourse Engine (6 Truth-Constrained Strategies) ─► RecourseRun (persistent run isolation)
   │      └─► Optimizer (BoundedSubsetSearch: cost minimization + phone/email/section/evidence invariants)
   │             └─► 4-Step Verifier (Source Provenance + Labeled NER/Metric/Date Check + Batched Compound NLI + Optional Non-Overriding LLM Advisory)
   │
   ├─► Recommendation Review (Confirm / Reject / Explicit Select-Deselect / Strict Backend Acceptance Policy)
   │      └─► Atomic Acceptance (creates immutable ResumeVersion v2+ & recalculates real hybrid ATS score)
   │
   └─► Export Service (UTF-8 .txt & ReportLab multi-page Unicode-safe .pdf) + Experiment Logger / Research Dashboard
```

---

## Core Architectural Invariants

1. **Immutability**: Original `ResumeDocument`, v1 `ResumeVersion`, `CandidateFact.original_claim_text`, and append-only `ExperimentRun` records are never overwritten after persistence.
2. **Evidence Grounding**: Factual edits must link non-empty, candidate-owned `CandidateFact` records, none of which may be `Unsupported`.
3. **Run Isolation**: Every `POST /api/recourse/generate` call persists a `RecourseRun` record linking its generated `ProposedEdit` rows, optimization config, ATS config, and verification reports.
4. **Consistency Across Subsystems**: The ATS analysis API, counterfactual optimizer, research baseline runner, and final acceptance scorer use the same `ats_scorer.score` hybrid formulation (`skill_overlap * w1 + semantic_similarity * w2`).
5. **Keyless Local-First Design**: Local mode (`LLM_ENABLED=false`) runs cleanly with zero paid API keys. Optional OpenAI mode adds `generic_llm` baseline generation, truth-constrained wording refinement, personalized explanations, and advisory review notes without relaxing deterministic safety checks.

