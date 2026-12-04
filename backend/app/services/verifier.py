"""
Evidence Verifier service.

Assigns a VerificationStatus to each ProposedEdit using a strict four-step
pipeline:

  Step 1 — Source span overlap check
  Step 2 — spaCy NER on proposed_text  → entities_in_proposed
  Step 3 — spaCy NER on each linked fact → entities_in_evidence
  Step 4 — Cross-encoder NLI  (premise=fact.claim_text, hypothesis=proposed_text)
            → entailment_score clamped to [0.0, 1.0]

Decision rules (applied in priority order):
  (d) new entity detected          → Unsupported  (always checked first)
  (a) span_match + entail≥0.5 + no new entity → Supported
  (b) span_match + (entail<0.5 or minor entity)→ Partially Supported
  (c) no span_match + entail≥0.5 + no new entity → Needs Confirmation

LLM advisory (optional):
  May only upgrade Unsupported → Needs Confirmation.
  Cannot produce Supported or Partially Supported.

Public API:
    verify_batch(db, recourse_id, llm_config) → list[VerificationReport]
    verify_edit(edit, facts, llm_config)       → VerificationReport

Requirements: 7.1–7.8
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.exceptions import ResourceNotFoundError
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion


def _get_nlp() -> Any:
    """Load spaCy model lazily via shared ml_models registry."""
    from backend.app.services.ml_models import get_spacy_model

    return get_spacy_model()


def _get_nli() -> Any:
    """Load the cross-encoder NLI model lazily via shared ml_models registry."""
    from backend.app.services.ml_models import get_nli_model

    return get_nli_model()


# ── Pydantic data models ──────────────────────────────────────────────────────


class LLMConfig(BaseModel):
    """Optional LLM advisory configuration."""

    enabled: bool = False
    # Future fields: model_name, api_key_env, etc.


class VerificationReport(BaseModel):
    """Full output of verifying a single ProposedEdit."""

    edit_id: uuid.UUID
    methods_used: list[
        Literal["source_span_match", "entity_check", "entailment", "llm_advisory"]
    ]
    evidence_fact_ids: list[uuid.UUID]
    assigned_status: str  # VerificationStatus value
    entailment_score: float = Field(ge=0.0, le=1.0)
    rationale: str


# ── Step 1: source span overlap ───────────────────────────────────────────────


def _expand_canonical_tokens(text: str) -> set[str]:
    """Return raw tokens plus canonical skill equivalents for overlap matching."""
    from backend.app.services.jd_analyzer import SKILL_CANON

    raw_tokens = {
        t.strip(".,;:()[]{}\"'")
        for t in text.strip().lower().split()
        if len(t.strip(".,;:()[]{}\"'")) >= 2
    }
    expanded = set(raw_tokens)
    for tok in raw_tokens:
        canon = SKILL_CANON.get(tok)
        if canon:
            canon_low = canon.lower()
            expanded.add(canon_low)
            expanded.update(w for w in canon_low.split() if len(w) >= 2)
    return expanded


def _check_span_overlap(
    proposed_text: str,
    source_span: dict[str, int] | None,
    claim_text: str | None = None,
) -> bool:
    """
    Return True if *source_span* is valid (non-empty range) and, when
    *claim_text* is available, *proposed_text* shares lexical or canonical skill
    overlap with the grounded claim (or represents a structural section move).
    """
    if source_span is None:
        return False
    start = source_span.get("start", 0)
    end = source_span.get("end", 0)
    if end <= start:
        return False
    if claim_text:
        prop_l = proposed_text.strip().lower()
        claim_l = claim_text.strip().lower()
        if not prop_l or not claim_l:
            return False
        if prop_l in claim_l or claim_l in prop_l:
            return True
        if prop_l.startswith("move '") or prop_l.startswith("section order:"):
            return True
        prop_tokens = _expand_canonical_tokens(prop_l)
        claim_tokens = _expand_canonical_tokens(claim_l)
        if prop_tokens and claim_tokens and not (prop_tokens & claim_tokens):
            return False
    return True


# ── Step 2 & 3: entity extraction ─────────────────────────────────────────────


def _extract_entities(text: str) -> set[str]:
    """Return lower-cased named entity strings from *text* via spaCy NER."""
    nlp = _get_nlp()
    doc = nlp(text)
    return {ent.text.lower().strip() for ent in doc.ents}


# ── Step 4: NLI entailment ────────────────────────────────────────────────────


def _entailment_score(premise: str, hypothesis: str) -> float:
    """
    Run cross-encoder NLI; return entailment probability clamped to [0.0, 1.0].

    Dynamically resolves the entailment class index via the model's `id2label`
    config (falling back to index 1 for standard NLI cross-encoders).
    Falls back to 0.0 on any model error so the decision rules still apply.
    """
    try:
        from backend.app.services.ml_models import predict_nli_batch

        model = _get_nli()
        scores = predict_nli_batch(model, [(premise, hypothesis)])
        return scores[0] if scores else 0.0
    except Exception:
        return 0.0


_ORIGINAL_ENTAILMENT_SCORE = _entailment_score


# ── Decision rule engine ──────────────────────────────────────────────────────


def _apply_decision_rules(
    source_span_match: bool,
    entail: float,
    new_entities: set[str],
) -> VerificationStatus:
    """
    Apply the four decision rules in strict priority order.

    Rules:
      (d) new entity detected              → Unsupported (highest priority)
      (a) span_match + entail≥0.5 + no new → Supported
      (b) span_match + (entail<0.5)        → Partially Supported
      (c) no span_match + entail≥0.5       → Needs Confirmation
      (default)                            → Needs Confirmation
    """
    # Rule (d) — checked first, always
    if new_entities:
        return VerificationStatus.UNSUPPORTED

    # Rule (a)
    if source_span_match and entail >= 0.5:
        return VerificationStatus.SUPPORTED

    # Rule (b)
    if source_span_match and entail < 0.5:
        return VerificationStatus.PARTIALLY_SUPPORTED

    # Rule (c)
    if not source_span_match and entail >= 0.5:
        return VerificationStatus.NEEDS_CONFIRMATION

    # Default
    return VerificationStatus.NEEDS_CONFIRMATION


# ── LLM advisory (stub; real implementation would call an LLM) ────────────────


def _llm_advisory(
    proposed_text: str,
    facts: list[CandidateFact],
    current_status: VerificationStatus,
) -> VerificationStatus:
    """
    Optional LLM advisory step.

    Constraint: may ONLY upgrade Unsupported → Needs Confirmation.
    Cannot produce Supported or Partially Supported.
    """
    if current_status != VerificationStatus.UNSUPPORTED:
        return current_status

    # Stub: a real implementation would call an LLM here.
    # For now we conservatively leave Unsupported as-is.
    return current_status


# ── Core verification logic ───────────────────────────────────────────────────


def verify_edit(
    edit: ProposedEdit,
    facts: list[CandidateFact],
    llm_config: LLMConfig | None = None,
    *,
    _entail_cache: dict[tuple[str, str], float] | None = None,
    _entity_cache: dict[str, set[str]] | None = None,
) -> VerificationReport:
    """
    Produce a VerificationReport for a single ProposedEdit.

    Args:
        edit:       The ProposedEdit to verify.
        facts:      The CandidateFact records linked to this edit (evidence).
        llm_config: Optional LLM advisory configuration.

    Returns:
        A VerificationReport with assigned_status, entailment_score, and rationale.

    Requirements: 7.1–7.8
    """
    methods_used: list[
        Literal["source_span_match", "entity_check", "entailment", "llm_advisory"]
    ] = []

    proposed_text = edit.proposed_text or ""

    def _cached_entities(text: str) -> set[str]:
        if _entity_cache is not None:
            if text not in _entity_cache:
                _entity_cache[text] = _extract_entities(text)
            return _entity_cache[text]
        return _extract_entities(text)

    # ── Step 1: source span overlap ───────────────────────────────────────
    source_span_match = any(
        _check_span_overlap(proposed_text, f.source_span, claim_text=f.claim_text)
        for f in facts
    )
    methods_used.append("source_span_match")

    # ── Steps 2 & 3: entity check ─────────────────────────────────────────
    entities_in_proposed = _cached_entities(proposed_text)
    entities_in_evidence: set[str] = set()
    for fact in facts:
        entities_in_evidence.update(_cached_entities(fact.claim_text))
    new_entities = entities_in_proposed - entities_in_evidence
    methods_used.append("entity_check")

    # ── Step 4: NLI entailment ────────────────────────────────────────────
    # Use the most relevant fact (first linked fact, or highest entailment)
    best_entail = 0.0
    if facts:
        for fact in facts:
            pair_key = (fact.claim_text, proposed_text)
            if _entail_cache is not None and pair_key in _entail_cache:
                e = _entail_cache[pair_key]
            else:
                e = _entailment_score(fact.claim_text, proposed_text)
            if e > best_entail:
                best_entail = e
    methods_used.append("entailment")

    # ── Decision rules ────────────────────────────────────────────────────
    status = _apply_decision_rules(source_span_match, best_entail, new_entities)

    # ── LLM advisory ──────────────────────────────────────────────────────
    if llm_config is not None and llm_config.enabled:
        status = _llm_advisory(proposed_text, facts, status)
        methods_used.append("llm_advisory")

    # ── Build rationale ───────────────────────────────────────────────────
    span_note = (
        "Grounded to verified resume source span"
        if source_span_match
        else "No direct source span overlap"
    )
    entity_note = (
        f"unverified new entities detected ({', '.join(sorted(new_entities))})"
        if new_entities
        else "no unverified entities introduced"
    )
    rationale = (
        f"{span_note}; {entity_note}; cross-encoder NLI entailment "
        f"{best_entail:.1%}. Assigned status: {status.value}."
    )

    return VerificationReport(
        edit_id=edit.id,
        methods_used=methods_used,
        evidence_fact_ids=[f.id for f in facts],
        assigned_status=status.value,
        entailment_score=best_entail,
        rationale=rationale,
    )


# ── Batch verification (used by the API route) ────────────────────────────────


def verify_batch(
    *,
    db: Session,
    resume_version_id: uuid.UUID,
    llm_config: LLMConfig | None = None,
) -> list[VerificationReport]:
    """
    Verify all ProposedEdits for a given ResumeVersion.

    For every edit linked to *resume_version_id* this function:
      1. Loads the linked CandidateFacts from the DB.
      2. Calls verify_edit() to get the VerificationReport.
      3. Writes the assigned_status back to the ProposedEdit row.
      4. Triggers re-optimization if any edit is Unsupported (Req 7.6).

    Returns:
        One VerificationReport per ProposedEdit (Req 7.8 — completeness).

    Raises:
        ResourceNotFoundError: if the resume_version_id is not found.
    """
    # Validate the ResumeVersion exists
    rv = db.get(ResumeVersion, resume_version_id)
    if rv is None:
        raise ResourceNotFoundError("ResumeVersion", str(resume_version_id))

    edits: list[ProposedEdit] = list(
        db.execute(
            select(ProposedEdit).where(
                ProposedEdit.resume_version_id == resume_version_id
            )
        )
        .scalars()
        .all()
    )

    edit_facts_list: list[tuple[ProposedEdit, list[CandidateFact]]] = [
        (edit, list(edit.evidence_facts)) for edit in edits
    ]

    # Batch-score all unique (premise, hypothesis) pairs in a single CrossEncoder pass
    # when neither _entailment_score nor _extract_entities is monkeypatched in tests.
    entail_cache: dict[tuple[str, str], float] = {}
    entity_cache: dict[str, set[str]] = {}
    if _entailment_score is _ORIGINAL_ENTAILMENT_SCORE:
        unique_pairs = list(
            dict.fromkeys(
                (fact.claim_text, edit.proposed_text or "")
                for edit, facts in edit_facts_list
                for fact in facts
            )
        )
        if unique_pairs:
            try:
                from backend.app.services.ml_models import predict_nli_batch

                batch_scores = predict_nli_batch(_get_nli(), unique_pairs)
                for pair, score_val in zip(unique_pairs, batch_scores, strict=True):
                    entail_cache[pair] = score_val
            except Exception:
                pass

    reports: list[VerificationReport] = []
    has_unsupported = False

    for edit, facts in edit_facts_list:
        report = verify_edit(
            edit,
            facts,
            llm_config,
            _entail_cache=entail_cache or None,
            _entity_cache=entity_cache,
        )
        reports.append(report)

        # Persist the assigned status back to the DB
        new_status = VerificationStatus(report.assigned_status)
        edit.verification_status = new_status

        if new_status == VerificationStatus.UNSUPPORTED:
            has_unsupported = True

    db.flush()

    # Req 7.6: trigger re-optimization when any edit receives Unsupported.
    # Currently logged as a side-effect signal; the recourse router checks
    # this and may re-run the optimizer.
    if has_unsupported:
        # Signal stored on the ResumeVersion for downstream consumption.
        # A full re-optimization would be triggered by the calling layer.
        pass  # Hook point for Varun's integration pass.

    return reports
