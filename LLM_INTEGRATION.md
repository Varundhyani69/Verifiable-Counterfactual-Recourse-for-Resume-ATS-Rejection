# Optional OpenAI LLM Integration Guide

The system operates in two explicit modes configured purely through environment variables (`backend/app/services/llm_service.py`):

1. **Local AI Mode (`LLM_ENABLED=false`, default)**
   - Uses local HuggingFace `all-MiniLM-L6-v2` (SBERT), `cross-encoder/nli-MiniLM2-L6-H768` (NLI), `en_core_web_sm` (spaCy NER), deterministic edit synthesis, `BoundedSubsetSearch`, and heuristic research baselines (`original_resume`, `heuristic_baseline`).
   - Makes **zero external network API calls** and works without any OpenAI key.
2. **OpenAI-Enabled Mode (`LLM_ENABLED=true`)**
   - Uses the official OpenAI Python SDK (`openai >= 1.30.0`) via `OpenAIProvider`.

---

## Environment Configuration (`.env`)

```dotenv
LLM_ENABLED=false
LLM_PROVIDER=openai
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini

# Legacy fallbacks (checked only when primary vars are blank)
LLM_API_KEY=
LLM_MODEL=
```

- **Credential precedence**: `OPENAI_API_KEY` -> `LLM_API_KEY`
- **Model precedence**: `OPENAI_MODEL` -> `LLM_MODEL` -> `gpt-4o-mini`
- **Automatic `.env` loading**: `backend/app/main.py` loads `.env` (`load_dotenv(override=False)`) on FastAPI server startup while skipping `.env` during automated `pytest` runs so tests stay deterministic.
- Missing API key when `LLM_ENABLED=true` does not crash startup; requested LLM actions return a clear HTTP `503` `LLM_NOT_CONFIGURED` / `LLM_CONFIGURATION_ERROR` envelope while all local endpoints continue working.

---

## Four OpenAI Use Cases (and Safety Boundaries)

1. **Genuine Unconstrained LLM Baseline (`generic_llm`)**
   - Invoked by `baseline_service.run_baseline_experiment(..., baseline_method="generic_llm")` or `POST /api/experiments/run-baselines` (`include_llm=true`).
   - Completely separated from `heuristic_baseline` — heuristic outputs are **never** labeled `generic_llm`.
   - Tracks `prompt_tokens`, `completion_tokens`, `total_tokens`, `estimated_cost_usd`, and `duration_ms` on `ExperimentRun`.
2. **Truth-Constrained Resume Wording Refinement (`POST /api/recourse/refine-wording`)**
   - Accepts resume text/snippet, target JD requirements, and verified `CandidateFact` IDs.
   - Rejects responses citing unknown `cited_fact_ids` (`LLMResponseError`) and re-checks refined prose through deterministic NER entity guards (`verifier._check_entities`).
3. **Personalized Edit Explanations (`explanation_service.build_card`)**
   - Optionally enhances `prose_description` and `ats_improvement_reason` grounded solely in supplied evidence, JD requirements, cost, and score delta; falls back silently to deterministic explanations on provider error.
4. **Non-Overriding Verification Advisory (`verifier._llm_advisory`)**
   - Flags ambiguous phrasing, evidence gaps, contradictions, and compound claims for human review.
   - **Invariant**: LLM advisory can **never** upgrade `Unsupported` to `Supported` or `Partially Supported`, nor override deterministic entity/provenance rules.

---

## Security & Privacy Controls

- **PII Redaction**: `redact_contact_pii()` strips email addresses (`[REDACTED_EMAIL]`) and phone numbers (`[REDACTED_PHONE]`) before transmitting text to OpenAI.
- **Prompt Injection Defense**: Candidate text, evidence text, and JD snippets are delimited inside `<untrusted_resume_text>`, `<untrusted_evidence_text>`, and `<untrusted_jd_text>` tags (with breakout tags escaped) and paired with explicit system instructions to ignore directives inside untrusted content.
- **Explicit Disclosure**: `GET /api/llm/status` surfaces external processing mode and disclosure notices directly on the upload UI (`ResumeJDInputScreen.tsx`).

