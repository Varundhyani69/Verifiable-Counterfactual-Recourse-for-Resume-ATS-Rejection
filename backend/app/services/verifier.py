"""
Evidence Verifier service.

Assigns a VerificationStatus to each ProposedEdit using a strict four-step
pipeline:

  Step 1 — Source provenance & span grounding verification
  Step 2 — spaCy NER + factual pattern detection on proposed_text
  Step 3 — spaCy NER + canonical normalization on linked CandidateFacts
  Step 4 — Cross-encoder NLI (compound-claim aware, batched, model-error safe)

Decision rules (applied in priority order):
  (d) new entity / evidence conflict / missing evidence → Unsupported
  (m) NLI model unavailable                             → Needs Confirmation
  (a) span_match + entail >= threshold + no new entity  → Supported
  (b) span_match + entail <  threshold                  → Partially Supported
  (c) no span_match                                     → Needs Confirmation

Optional LLM advisory may flag ambiguity, gaps, or compound claims for manual
review, and can NEVER convert Unsupported into Supported or Partially Supported.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.exceptions import ResourceNotFoundError
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_document import ResumeDocument
from backend.app.models.resume_version import ResumeVersion

logger = logging.getLogger(__name__)

_HIGH_RISK_ENTITY_LABELS: set[str] = {
    "PERSON", "ORG", "GPE", "LOC", "DATE", "PRODUCT",
    "PERCENT", "CARDINAL", "MONEY", "QUANTITY", "NORP", "FAC", "EVENT",
    "WORK_OF_ART", "LAW", "TIME",
}

_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|x|\+|k|m|b|ms|sec|years?|yrs?)\b", re.I)
_YEAR_RANGE_RE = re.compile(
    r"\b(?:19|20)\d{2}(?:\s*[–—-]\s*(?:(?:19|20)\d{2}|present|current))?\b", re.I
)
_TEAM_SIZE_RE = re.compile(
    r"\b(?:team\s+of\s+\d+|\d+\+?\s+(?:engineers|developers|people|members))\b", re.I
)
_CERT_RE = re.compile(
    r"\b(?:aws\s+certified|azure\s+certified|google\s+certified|pmp|cissp|cka|cks|ckad|scrum\s+master)\b",
    re.I,
)


def _default_entail_threshold() -> float:
    raw = os.environ.get("VERIFIER_ENTAIL_THRESHOLD", "0.5")
    try:
        val = float(raw)
        return max(0.0, min(1.0, val))
    except ValueError:
        return 0.5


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
    provider: str | None = None
    model_name: str | None = None


class VerificationReport(BaseModel):
    """Full structured output of verifying a single ProposedEdit."""

    edit_id: uuid.UUID
    methods_used: list[
        Literal["source_span_match", "entity_check", "entailment", "llm_advisory"]
    ]
    evidence_fact_ids: list[uuid.UUID]
    assigned_status: str  # VerificationStatus value
    entailment_score: float = Field(ge=0.0, le=1.0)
    rationale: str
    new_entities: list[str] = Field(default_factory=list)
    source_grounding: str = "unchecked"
    model_available: bool = True
    model_error: str | None = None
    advisory_notes: list[str] = Field(default_factory=list)


# ── Step 1: source span & provenance verification ─────────────────────────────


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
    Return True if *source_span* is valid (non-empty range) and *proposed_text*
    shares lexical or canonical skill overlap with the grounded claim.
    """
    if source_span is None:
        return False
    start = source_span.get("start", 0)
    end = source_span.get("end", 0)
    if start < 0 or end <= start:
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


def _verify_source_provenance(
    proposed_text: str,
    facts: list[CandidateFact],
    *,
    source_docs_by_id: dict[uuid.UUID, ResumeDocument] | None = None,
    expected_candidate_id: uuid.UUID | None = None,
) -> tuple[bool, str]:
    """
    Verify actual source-document provenance and span alignment for *facts*.

    Checks:
      - At least one linked fact exists and candidate ownership matches when provided.
      - When source_document is available, verifies offsets fit extracted_text
        and slice aligns with original_claim_text / claim_text.
      - Checks _check_span_overlap so valid offset alone is never sufficient.
    """
    if not facts:
        return False, "no_linked_evidence"

    failure_reasons: list[str] = []
    for fact in facts:
        fact_cand = getattr(fact, "candidate_id", None)
        if (
            expected_candidate_id is not None
            and fact_cand is not None
            and str(fact_cand) != str(expected_candidate_id)
        ):
            failure_reasons.append("cross_candidate_mismatch")
            continue

        span = getattr(fact, "source_span", None)
        if span is None:
            failure_reasons.append("missing_source_span")
            continue
        start = span.get("start", 0)
        end = span.get("end", 0)
        if start < 0 or end <= start:
            failure_reasons.append("invalid_span_bounds")
            continue

        doc_id = getattr(fact, "source_document_id", None)
        source_doc = (
            source_docs_by_id.get(doc_id)
            if (source_docs_by_id is not None and doc_id is not None)
            else None
        )
        if source_doc is None:
            maybe_doc = getattr(fact, "source_document", None)
            if isinstance(maybe_doc, ResumeDocument):
                source_doc = maybe_doc

        if source_doc is not None:
            if fact_cand is not None and str(source_doc.candidate_id) != str(fact_cand):
                failure_reasons.append("cross_candidate_mismatch")
                continue
            src_text = source_doc.extracted_text or ""
            if end > len(src_text):
                failure_reasons.append("span_exceeds_document")
                continue
            span_slice = " ".join(src_text[start:end].lower().split())
            orig_claim = getattr(fact, "original_claim_text", None)
            if not isinstance(orig_claim, str) or not orig_claim.strip():
                orig_claim = fact.claim_text
            orig_low = " ".join((orig_claim or "").lower().split())
            if orig_low and span_slice and (
                orig_low not in span_slice
                and span_slice not in orig_low
                and not (_expand_canonical_tokens(orig_low) & _expand_canonical_tokens(span_slice))
            ):
                failure_reasons.append("source_text_mismatch")
                continue

        if _check_span_overlap(proposed_text, span, claim_text=fact.claim_text):
            return True, "grounded"
        failure_reasons.append("no_span_overlap")

    return False, (failure_reasons[0] if failure_reasons else "no_span_overlap")


# ── Step 2 & 3: entity extraction & comparison ────────────────────────────────


def _canonical_entity_forms(entity: str) -> set[str]:
    """Return canonical lowercase variants so alias normalization isn't flagged as fake."""
    from backend.app.services.jd_analyzer import SKILL_CANON

    norm = entity.lower().strip()
    forms = {norm}
    if norm in SKILL_CANON:
        forms.add(SKILL_CANON[norm].lower())
    for alias, canon in SKILL_CANON.items():
        if canon.lower() == norm:
            forms.add(alias)
    return forms


def _extract_entities(text: str) -> set[str]:
    """Return lower-cased named entity strings from *text* via spaCy NER + factual patterns."""
    nlp = _get_nlp()
    doc = nlp(text)
    entities: set[str] = set()
    for ent in getattr(doc, "ents", []):
        raw_label = getattr(ent, "label_", "")
        label = raw_label if isinstance(raw_label, str) else ""
        if not label or label in _HIGH_RISK_ENTITY_LABELS:
            cleaned = str(ent.text).lower().strip()
            if cleaned:
                entities.add(cleaned)
    for pattern in (_YEAR_RANGE_RE, _TEAM_SIZE_RE, _CERT_RE):
        for match in pattern.finditer(text):
            entities.add(match.group(0).lower().strip())
    return entities


def _extract_factual_signals(text: str) -> set[str]:
    """Extract numeric metrics (%, multipliers) separately so only new metrics flag."""
    return {m.group(0).lower().strip() for m in _METRIC_RE.finditer(text)}


def check_introduced_entities(
    proposed_text: str,
    facts: list[CandidateFact],
) -> list[str]:
    """Return any named entities or numeric claims in *proposed_text* absent from *facts*."""
    proposed_entities = _extract_entities(proposed_text) | _extract_factual_signals(proposed_text)
    if not proposed_entities:
        return []
    evidence_entities: set[str] = set()
    for fact in facts:
        claim = fact.claim_text or ""
        for raw_ent in _extract_entities(claim) | _extract_factual_signals(claim):
            evidence_entities.update(_canonical_entity_forms(raw_ent))
    introduced = {
        ent
        for ent in proposed_entities
        if not (_canonical_entity_forms(ent) & evidence_entities)
    }
    return sorted(introduced)


# ── Step 4: NLI entailment ────────────────────────────────────────────────────


def _split_claims(text: str) -> list[str]:
    """Split compound text into individual verifiable clauses when multi-claim."""
    parts = [
        p.strip()
        for p in re.split(r"(?:[;\n]|(?<=[.!?])\s+)", text.strip())
        if len(p.strip().split()) >= 3
    ]
    return parts if len(parts) > 1 else [text.strip()]


def _entailment_score(premise: str, hypothesis: str) -> float:
    """
    Run cross-encoder NLI; return entailment probability clamped to [0.0, 1.0].

    Raises RuntimeError when called via internal detailed scorer so model errors
    stay distinct from legitimate 0.0 scores.
    """
    from backend.app.services.ml_models import predict_nli_batch

    model = _get_nli()
    scores = predict_nli_batch(model, [(premise, hypothesis)])
    return scores[0] if scores else 0.0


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
    threshold = _default_entail_threshold()
    if new_entities:
        return VerificationStatus.UNSUPPORTED
    if source_span_match and entail >= threshold:
        return VerificationStatus.SUPPORTED
    if source_span_match and entail < threshold:
        return VerificationStatus.PARTIALLY_SUPPORTED
    if not source_span_match and entail >= threshold:
        return VerificationStatus.NEEDS_CONFIRMATION
    return VerificationStatus.NEEDS_CONFIRMATION


# ── LLM advisory (strictly non-overriding) ────────────────────────────────────


def _llm_advisory(
    proposed_text: str,
    facts: list[CandidateFact],
    current_status: VerificationStatus,
    *,
    llm_config: LLMConfig | None = None,
    new_entities: list[str] | None = None,
    entailment_score: float | None = None,
) -> tuple[VerificationStatus, list[str]]:
    """
    Optional LLM advisory step.

    Constraint: may NEVER upgrade Unsupported to Supported or Partially Supported,
    and never overrides deterministic safety failures. Adds advisory notes when
    OpenAI is enabled via LLMSettings.
    """
    notes: list[str] = []
    if llm_config is None or not llm_config.enabled:
        return current_status, notes

    try:
        from backend.app.services.llm_service import (
            LLMDisabledError,
            LLMServiceError,
            LLMSettings,
            advise_on_verification,
        )

        settings = LLMSettings.from_env()
        if not settings.enabled:
            notes.append("LLM advisory requested but LLM_ENABLED=false (local mode).")
            return current_status, notes

        advisory, _meta = advise_on_verification(
            proposed_text=proposed_text,
            evidence_claims=[f.claim_text for f in facts],
            deterministic_status=current_status.value,
            new_entities=new_entities or [],
            entailment_score=entailment_score,
        )
        notes.append(advisory.advisory_summary)
        for gap in advisory.evidence_gaps[:3]:
            notes.append(f"Evidence gap: {gap}")
        for contradiction in advisory.contradictions[:3]:
            notes.append(f"Contradiction flagged: {contradiction}")
        if (
            advisory.compound_claims_detected or advisory.ambiguous_wording
        ) and current_status == VerificationStatus.SUPPORTED:
            return VerificationStatus.NEEDS_CONFIRMATION, notes
    except LLMDisabledError:
        notes.append("LLM advisory unavailable in local-only mode.")
    except LLMServiceError as exc:
        logger.warning("LLM advisory skipped (%s)", exc.code)
        notes.append(f"LLM advisory unavailable ({exc.code}).")
    except Exception as exc:  # pragma: no cover
        logger.warning("LLM advisory failed (%s)", type(exc).__name__)
        notes.append("LLM advisory unavailable due to provider error.")

    return current_status, notes


# ── Core verification logic ───────────────────────────────────────────────────


def verify_edit(
    edit: ProposedEdit,
    facts: list[CandidateFact],
    llm_config: LLMConfig | None = None,
    *,
    _entail_cache: dict[tuple[str, str], float] | None = None,
    _entity_cache: dict[str, set[str]] | None = None,
    _source_docs_by_id: dict[uuid.UUID, ResumeDocument] | None = None,
    _expected_candidate_id: uuid.UUID | None = None,
    _nli_error: str | None = None,
) -> VerificationReport:
    """
    Produce a VerificationReport for a single ProposedEdit.

    Args:
        edit:       The ProposedEdit to verify.
        facts:      The CandidateFact records linked to this edit (evidence).
        llm_config: Optional LLM advisory configuration.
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

    evidence_conflict = any(
        getattr(f, "verification_status", None) == VerificationStatus.UNSUPPORTED
        for f in facts
    )

    # ── Step 1: source span & provenance check ────────────────────────────
    source_span_match, grounding_code = _verify_source_provenance(
        proposed_text,
        facts,
        source_docs_by_id=_source_docs_by_id,
        expected_candidate_id=_expected_candidate_id,
    )
    if grounding_code == "cross_candidate_mismatch":
        evidence_conflict = True
    methods_used.append("source_span_match")

    # ── Steps 2 & 3: entity & metric check ────────────────────────────────
    entities_in_proposed = _cached_entities(proposed_text)
    entities_in_evidence: set[str] = set()
    for fact in facts:
        for ent in _cached_entities(fact.claim_text):
            entities_in_evidence.update(_canonical_entity_forms(ent))

    new_entities: set[str] = set()
    for ent in entities_in_proposed:
        if not (_canonical_entity_forms(ent) & entities_in_evidence):
            new_entities.add(ent)

    if facts:
        ev_metrics: set[str] = set()
        for fact in facts:
            ev_metrics.update(_extract_factual_signals(fact.claim_text))
        for metric in _extract_factual_signals(proposed_text):
            if metric not in ev_metrics:
                new_entities.add(metric)
    methods_used.append("entity_check")

    # ── Step 4: NLI entailment (compound-claim aware) ─────────────────────
    model_available = _nli_error is None
    model_error = _nli_error
    best_entail = 0.0

    clauses = _split_claims(proposed_text)
    if facts and model_available:
        clause_scores: list[float] = []
        for clause in clauses:
            best_for_clause = 0.0
            for fact in facts:
                pair_key = (fact.claim_text, clause)
                try:
                    if _entail_cache is not None and pair_key in _entail_cache:
                        e = _entail_cache[pair_key]
                    elif _entailment_score is _ORIGINAL_ENTAILMENT_SCORE and len(clauses) == 1:
                        single_key = (fact.claim_text, proposed_text)
                        if _entail_cache is not None and single_key in _entail_cache:
                            e = _entail_cache[single_key]
                        else:
                            e = _entailment_score(fact.claim_text, clause)
                    else:
                        e = _entailment_score(fact.claim_text, clause)
                except Exception as exc:
                    model_available = False
                    model_error = f"{type(exc).__name__}: {exc}"
                    logger.warning("NLI verification unavailable: %s", type(exc).__name__)
                    break
                if e > best_for_clause:
                    best_for_clause = e
            if not model_available:
                break
            clause_scores.append(best_for_clause)
        if model_available and clause_scores:
            best_entail = min(clause_scores)
    elif not facts:
        best_entail = 0.0
    methods_used.append("entailment")

    # ── Decision rules ────────────────────────────────────────────────────
    if evidence_conflict or new_entities:
        status = VerificationStatus.UNSUPPORTED
    elif not model_available:
        status = VerificationStatus.NEEDS_CONFIRMATION
    else:
        status = _apply_decision_rules(source_span_match, best_entail, new_entities)

    advisory_notes: list[str] = []
    if llm_config is not None and llm_config.enabled:
        status, advisory_notes = _llm_advisory(
            proposed_text,
            facts,
            status,
            llm_config=llm_config,
            new_entities=sorted(new_entities),
            entailment_score=best_entail if model_available else None,
        )
        methods_used.append("llm_advisory")

    # ── Build rationale ───────────────────────────────────────────────────
    span_note = (
        "Grounded to verified resume source span"
        if source_span_match
        else f"Not source-span grounded ({grounding_code})"
    )
    if evidence_conflict:
        span_note = f"Evidence conflict or cross-candidate mismatch ({grounding_code})"
    entity_note = (
        f"unverified new entities/metrics detected ({', '.join(sorted(new_entities))})"
        if new_entities
        else "no unverified entities introduced"
    )
    nli_note = (
        f"cross-encoder NLI entailment {best_entail:.1%}"
        if model_available
        else f"NLI model unavailable ({model_error})"
    )
    rationale = (
        f"{span_note}; {entity_note}; {nli_note}. Assigned status: {status.value}."
    )

    return VerificationReport(
        edit_id=edit.id,
        methods_used=methods_used,
        evidence_fact_ids=[f.id for f in facts],
        assigned_status=status.value,
        entailment_score=best_entail,
        rationale=rationale,
        new_entities=sorted(new_entities),
        source_grounding=grounding_code,
        model_available=model_available,
        model_error=model_error,
        advisory_notes=advisory_notes,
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

    For every edit linked to *resume_version_id*:
      1. Loads linked CandidateFacts and parent ResumeDocuments for provenance checks.
      2. Batches unique (claim_text, clause) pairs through NLI in a single pass.
      3. Evaluates verify_edit() and persists assigned VerificationStatus.
      4. Tracks NLI availability explicitly (no silent fake zeroing on errors).
    """
    rv = db.get(ResumeVersion, resume_version_id)
    if rv is None:
        raise ResourceNotFoundError("ResumeVersion", str(resume_version_id))

    expected_candidate_id = (
        rv.original_resume.candidate_id
        if getattr(rv, "original_resume", None) is not None
        else None
    )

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

    doc_ids = {
        fact.source_document_id
        for _edit, facts in edit_facts_list
        for fact in facts
        if getattr(fact, "source_document_id", None) is not None
    }
    source_docs_by_id: dict[uuid.UUID, ResumeDocument] = {}
    if doc_ids:
        docs = db.execute(
            select(ResumeDocument).where(ResumeDocument.id.in_(doc_ids))
        ).scalars().all()
        source_docs_by_id = {d.id: d for d in docs}

    entail_cache: dict[tuple[str, str], float] = {}
    entity_cache: dict[str, set[str]] = {}
    batch_nli_error: str | None = None

    if _entailment_score is _ORIGINAL_ENTAILMENT_SCORE:
        unique_pairs = list(
            dict.fromkeys(
                (fact.claim_text, clause)
                for edit, facts in edit_facts_list
                for clause in _split_claims(edit.proposed_text or "")
                for fact in facts
            )
        )
        if unique_pairs:
            try:
                from backend.app.services.ml_models import predict_nli_batch

                batch_scores = predict_nli_batch(_get_nli(), unique_pairs)
                for pair, score_val in zip(unique_pairs, batch_scores, strict=True):
                    entail_cache[pair] = score_val
            except Exception as exc:
                batch_nli_error = f"{type(exc).__name__}: {exc}"
                logger.warning("Batch NLI failed: %s", type(exc).__name__)

    reports: list[VerificationReport] = []
    for edit, facts in edit_facts_list:
        report = verify_edit(
            edit,
            facts,
            llm_config,
            _entail_cache=entail_cache or None,
            _entity_cache=entity_cache,
            _source_docs_by_id=source_docs_by_id or None,
            _expected_candidate_id=expected_candidate_id,
            _nli_error=batch_nli_error,
        )
        reports.append(report)
        edit.verification_status = VerificationStatus(report.assigned_status)

    db.flush()
    return reports
