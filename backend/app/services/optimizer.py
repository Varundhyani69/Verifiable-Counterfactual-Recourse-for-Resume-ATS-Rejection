"""
Optimizer service.

Selects the minimum-cost feasible subset of ProposedEdits that causes
the simulated ATS score to meet or exceed the configured threshold while
satisfying all structural constraints and the fabrication prohibition.

Algorithm: BoundedSubsetSearch
  1. Sort edits ascending by estimated edit cost
  2. Enumerate subsets smallest-first (size 1, 2, 3, …)
  3. For each subset:
     a. Apply edits to resume text
     b. Score with ATS_Scorer
     c. Check structural constraints
     d. Check fabrication guard
     e. Track best feasible result
  4. Apply minimality post-processing: remove any redundant edit

Edit cost formula (Req 6.2):
  C(e) = w1 × norm_levenshtein(original, proposed)
       + w2 × (changed_statements / total_statements)
       + w3 × (1 − SBERT_cosine(original, proposed))
       + w4 × (moved_sections / total_sections)
  Default weights: w1=w2=w3=w4=0.25

Constraints checked (Req 6.3):
  - All named sections in original resume are present in revised resume
  - Contact block (name, email, phone) is unchanged
  - Every CandidateFact claim text is represented in revised resume

Fabrication is NEVER relaxed (Req 6.7).

Public API:
    optimize(db, edits, resume_version, config) → OptimizationResult

Requirements: 6.1–6.7
"""

from __future__ import annotations

import math
import re
from itertools import combinations
from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import EditType, VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion
from backend.app.schemas.recourse import OptimizationConfig

# ── Constants ─────────────────────────────────────────────────────────────────

# Maximum subset size to enumerate (performance guard for large edit sets)
MAX_SUBSET_SIZE = 10

# Edit types that alter only layout/ordering rather than introducing factual claims
_FORMATTING_ONLY_EDIT_TYPES = {
    EditType.REORDER,
    EditType.REORGANIZE_SECTIONS,
}

# Words that signal section headings
_SECTION_SIGNALS = {
    "experience", "education", "skills", "projects", "certifications",
    "achievements", "summary", "objective", "publications", "awards",
    "responsibilities", "work history", "employment", "qualifications",
}

# Regex patterns for contact block detection
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"[\+\(]?[0-9][0-9\s\-\(\)]{7,}[0-9]")


# ── OptimizationResult ────────────────────────────────────────────────────────


class PartialResult:
    """Lowest-cost partial subset found when optimization is infeasible."""

    def __init__(
        self,
        edits: list[ProposedEdit],
        total_edit_cost: float,
        projected_score: float,
    ) -> None:
        self.edits = edits
        self.total_edit_cost = total_edit_cost
        self.projected_score = projected_score


class OptimizationResult:
    """Result of running BoundedSubsetSearch."""

    def __init__(
        self,
        *,
        status: str,  # "feasible" | "infeasible"
        accepted_edits: list[ProposedEdit],
        total_edit_cost: float,
        projected_score: float,
        projected_decision: str,  # "pass" | "fail"
        constraints_violated: list[str] | None = None,
        partial_result: PartialResult | None = None,
        search_evaluations: int = 0,
        search_budget: int = 0,
        is_globally_optimal: bool = False,
        scoring_mode: str = "hybrid_ats",
    ) -> None:
        self.status = status
        self.accepted_edits = accepted_edits
        self.total_edit_cost = total_edit_cost
        self.projected_score = projected_score
        self.projected_decision = projected_decision
        self.constraints_violated = constraints_violated
        self.partial_result = partial_result
        self.search_evaluations = search_evaluations
        self.search_budget = search_budget
        self.is_globally_optimal = is_globally_optimal
        self.scoring_mode = scoring_mode


# ── Helper: extract section headings ─────────────────────────────────────────

def _extract_section_headings(text: str) -> set[str]:
    """Return lower-cased section heading words found in the text."""
    headings: set[str] = set()
    for line in text.split("\n"):
        stripped = line.strip().lower()
        if any(sig in stripped for sig in _SECTION_SIGNALS) and len(stripped) < 50:
            headings.add(stripped)
    return headings


def _count_heading_occurrences(text: str) -> dict[str, int]:
    """Count occurrences of each detected section heading line."""
    counts: dict[str, int] = {}
    for line in text.split("\n"):
        stripped = line.strip().lower()
        if any(sig in stripped for sig in _SECTION_SIGNALS) and len(stripped) < 50:
            counts[stripped] = counts.get(stripped, 0) + 1
    return counts


# ── Helper: extract contact block ────────────────────────────────────────────

def _normalize_phone(raw: str) -> str:
    """Normalize a phone string to digits for invariant comparison."""
    digits = re.sub(r"\D", "", raw)
    return digits[-10:] if len(digits) > 10 else digits


def _extract_contact_block(text: str) -> dict[str, str]:
    """Extract email and phone from the first 500 characters of text."""
    header = text[:500]
    emails = _EMAIL_RE.findall(header)
    phones = _PHONE_RE.findall(header)
    return {
        "email": emails[0].lower() if emails else "",
        "phone": phones[0].strip() if phones else "",
    }


def _passes_evidence_policy(edit: ProposedEdit) -> bool:
    """
    Enforce strict factual grounding requirements on candidate edits.

    - Formatting-only edits (REORDER / REORGANIZE_SECTIONS) do not require
      linked evidence facts, though if facts are linked none may be UNSUPPORTED.
    - All factual edits MUST have at least one linked evidence fact, and
      EVERY linked fact must be non-UNSUPPORTED.
    """
    facts = list(edit.evidence_facts or [])
    if edit.edit_type in _FORMATTING_ONLY_EDIT_TYPES:
        return all(f.verification_status != VerificationStatus.UNSUPPORTED for f in facts)
    if not facts:
        return False
    return all(f.verification_status != VerificationStatus.UNSUPPORTED for f in facts)


# ── Helper: apply edits to resume text ───────────────────────────────────────

def _apply_edits(base_text: str, edits: list[ProposedEdit]) -> str:
    """
    Apply a set of ProposedEdits to *base_text* using the shared export renderer.

    Passing ``skip_unsupported=False`` preserves pre-verification candidate
    evaluation while matching the exported text representation 1:1.
    """
    from backend.app.services.export_service import render_revised_text

    return render_revised_text(
        base_text,
        edits,
        skip_unsupported=False,
        strip_output=False,
    )


# ── Helper: score text against JD ────────────────────────────────────────────

def _simple_score(
    resume_text: str,
    jd_requirement_skills: list[str],
) -> float:
    """
    Lightweight ATS score proxy for optimization.

    Uses skill overlap only (no SBERT) to keep unit tests and fallback
    optimization fast. Returns a float in [0.0, 1.0].
    """
    if not jd_requirement_skills:
        return 0.0

    resume_lower = resume_text.lower()
    matched = sum(
        1 for skill in jd_requirement_skills if skill.lower() in resume_lower
    )
    return min(1.0, matched / len(jd_requirement_skills))


_ORIGINAL_SIMPLE_SCORE = _simple_score


def _score_candidate(
    resume_text: str,
    jd_requirement_skills: list[str],
    jd_text: str | None,
    threshold: float,
    score_cache: dict[str, float],
    skill_overlap_weight: float = 0.5,
    sbert_weight: float = 0.5,
) -> tuple[float, str]:
    """
    Evaluate revised resume against the ATS model and return `(score, scoring_mode)`.

    Uses full `ats_scorer.score` (skill overlap + SBERT cosine) when *jd_text*
    is available and `_simple_score` has not been monkeypatched by tests.
    Never silently falls back to skill-only scoring if full ATS scoring fails.
    """
    if jd_text is not None and _simple_score is _ORIGINAL_SIMPLE_SCORE:
        if resume_text in score_cache:
            return score_cache[resume_text], "hybrid_ats"

        from backend.app.services.ats_scorer import ScoringConfig
        from backend.app.services.ats_scorer import score as ats_score

        res = ats_score(
            resume_text,
            jd_text,
            ScoringConfig(
                skill_overlap_weight=skill_overlap_weight,
                sbert_weight=sbert_weight,
                threshold=threshold,
                sbert_model_name="all-MiniLM-L6-v2",
            ),
        )
        score_cache[resume_text] = res.total_score
        return res.total_score, "hybrid_ats"

    if resume_text in score_cache:
        return score_cache[resume_text], "skill_only_fallback"

    val = _simple_score(resume_text, jd_requirement_skills)
    score_cache[resume_text] = val
    return val, "skill_only_fallback"


# ── Helper: structural constraint check ──────────────────────────────────────

def _check_structural_constraints(
    original_text: str,
    revised_text: str,
    usable_facts: list[CandidateFact],
) -> list[str]:
    """
    Check Req 6.3 structural invariants.

    Returns a list of violated constraint names:
      - "section_preservation"
      - "contact_block"
      - "fact_preservation"
    """
    violated: list[str] = []

    # (a) All named sections preserved and no newly duplicated section headings
    orig_counts = _count_heading_occurrences(original_text)
    rev_counts = _count_heading_occurrences(revised_text)
    orig_sections = set(orig_counts.keys())
    rev_sections = set(rev_counts.keys())
    if orig_sections and not orig_sections.issubset(rev_sections) or any(
        rev_counts.get(h, 0) > max(1, orig_counts.get(h, 0))
        for h in rev_counts
    ):
        violated.append("section_preservation")

    # (b) Contact block (email + phone) unchanged
    orig_contact = _extract_contact_block(original_text)
    rev_contact = _extract_contact_block(revised_text)
    if orig_contact["email"] and orig_contact["email"] != rev_contact["email"] or (
        orig_contact["phone"]
        and _normalize_phone(orig_contact["phone"])
        != _normalize_phone(rev_contact["phone"])
    ):
        violated.append("contact_block")

    # (c) Every CandidateFact represented in revised text
    rev_lower = revised_text.lower()
    for fact in usable_facts:
        claim = fact.claim_text.strip()
        if not claim:
            continue
        # Allow partial match — at least 60% of the claim tokens must appear
        tokens = [t for t in claim.lower().split() if len(t) > 2]
        if not tokens:
            continue
        found = sum(1 for t in tokens if t in rev_lower)
        if found / len(tokens) < 0.6:
            violated.append("fact_preservation")
            break  # One failure is enough

    return violated


# ── Levenshtein distance ──────────────────────────────────────────────────────

def _levenshtein(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    # Use two-row DP for memory efficiency
    prev = list(range(lb + 1))
    curr = [0] * (lb + 1)
    for i in range(1, la + 1):
        curr[0] = i
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[lb]


def _get_sbert() -> Any:
    """Load Sentence-BERT model lazily via shared ml_models registry."""
    from backend.app.services.ml_models import get_sbert_model

    return get_sbert_model()


def _sbert_cosine(text_a: str, text_b: str) -> float:
    from backend.app.services.ml_models import cosine_similarity_cached

    return cosine_similarity_cached(_get_sbert(), text_a, text_b)


# ── Edit cost formula (Req 6.2) ───────────────────────────────────────────────

def compute_edit_cost(
    edit: ProposedEdit,
    original_resume: str,
    config: OptimizationConfig,
) -> float:
    """
    Compute the composite edit cost for a single ProposedEdit.

    C(e) = w1 × norm_levenshtein
         + w2 × changed_statements_ratio
         + w3 × semantic_change
         + w4 × moved_sections_ratio

    All sub-components are in [0.0, 1.0].  The result is in [0.0, 1.0].
    """
    orig = edit.original_text
    prop = edit.proposed_text

    if not orig and not prop:
        return 0.0

    # Sub-component 1: Normalized Levenshtein distance
    max_len = max(len(orig), len(prop), 1)
    lev_dist = _levenshtein(orig, prop)
    norm_lev = min(1.0, lev_dist / max_len)

    # Sub-component 2: Changed statements ratio (splits on sentences and bullet lines)
    total_stmts = max(
        len([s for s in re.split(r"[.!?\n]+", original_resume) if s.strip()]), 1
    )
    changed_count = max(
        1,
        len([s for s in re.split(r"[.!?\n]+", prop or orig) if s.strip()]),
    )
    changed_stmts_ratio = min(1.0, changed_count / total_stmts)

    # Sub-component 3: Semantic change (1 - SBERT cosine)
    try:
        similarity = _sbert_cosine(orig, prop) if orig and prop else 1.0
    except Exception:
        similarity = 0.5
    if not math.isfinite(similarity):
        similarity = 0.5
    semantic_change = max(0.0, min(1.0, 1.0 - similarity))

    # Sub-component 4: Moved sections ratio
    total_sections = max(
        len([
            line for line in original_resume.split("\n")
            if any(sig in line.lower() for sig in _SECTION_SIGNALS)
            and len(line.strip()) < 50
        ]),
        1,
    )
    moved_sections = (
        1 if edit.edit_type in (EditType.REORGANIZE_SECTIONS, EditType.REORDER)
        else 0
    )
    moved_sections_ratio = min(1.0, moved_sections / total_sections)

    cost = (
        config.levenshtein_weight * norm_lev
        + config.changed_statements_weight * changed_stmts_ratio
        + config.semantic_change_weight * semantic_change
        + config.moved_sections_weight * moved_sections_ratio
    )
    if not math.isfinite(cost):
        return 1.0
    return min(1.0, max(0.0, cost))


# ── BoundedSubsetSearch ───────────────────────────────────────────────────────

def optimize(
    *,
    db: Session,
    edits: list[ProposedEdit],
    resume_version: ResumeVersion,
    usable_facts: list[CandidateFact],
    jd_requirement_skills: list[str],
    config: OptimizationConfig,
    jd_text: str | None = None,
) -> OptimizationResult:
    """
    Select the minimum-cost feasible subset of edits.

    Args:
        db: Active database session (used to persist updated edit costs).
        edits: All ProposedEdits generated for this recourse request.
        resume_version: The baseline ResumeVersion to improve.
        usable_facts: Non-Unsupported CandidateFacts for constraint checking.
        jd_requirement_skills: Flat list of normalized skill strings from the JD.
        config: Optimization hyperparameters.
        jd_text: Optional raw JD text to score candidates with the full ATS model.

    Returns:
        OptimizationResult with status, accepted_edits, costs, and scores.
    """
    dedup_skills = list(dict.fromkeys(jd_requirement_skills))
    score_cache: dict[str, float] = {}
    base_text = resume_version.content
    skill_w = config.skill_overlap_weight
    sbert_w = config.sbert_weight
    baseline_score, scoring_mode = _score_candidate(
        base_text,
        dedup_skills,
        jd_text,
        config.threshold,
        score_cache,
        skill_overlap_weight=skill_w,
        sbert_weight=sbert_w,
    )

    # ── Compute edit costs and sort ascending ──────────────────────────────
    for edit in edits:
        cost = compute_edit_cost(edit, base_text, config)
        edit.edit_cost = cost

    sorted_edits = sorted(edits, key=lambda e: e.edit_cost)

    # Track best partial result
    best_partial_edits: list[ProposedEdit] = []
    best_partial_score: float = baseline_score
    best_partial_cost: float = 0.0

    best_feasible_edits: list[ProposedEdit] | None = None
    best_feasible_cost: float = float("inf")
    best_feasible_score: float = 0.0
    all_constraints_violated: set[str] = set()

    max_size = min(len(sorted_edits), getattr(config, "max_subset_size", MAX_SUBSET_SIZE))
    max_sbert_evals = getattr(config, "max_sbert_evals", 64)
    budget_exhausted = False

    # ── Enumerate subsets smallest-first ──────────────────────────────────
    for size in range(1, max_size + 1):
        if best_feasible_edits is not None:
            break

        for subset in combinations(sorted_edits, size):
            if len(score_cache) >= max_sbert_evals and jd_text is not None:
                budget_exhausted = True
                break
            subset_list = list(subset)
            total_cost = sum(e.edit_cost for e in subset_list)

            # Prune: can't beat current best
            if best_feasible_edits is not None and total_cost >= best_feasible_cost:
                continue

            # Check strict evidence grounding BEFORE scoring — NEVER relaxed
            all_facts_supported = all(_passes_evidence_policy(e) for e in subset_list)
            if not all_facts_supported:
                all_constraints_violated.add("fabrication")
                continue

            # Apply edits via shared renderer
            revised_text = _apply_edits(base_text, subset_list)

            # Check structural constraints
            violated = _check_structural_constraints(
                base_text, revised_text, usable_facts
            )
            if violated:
                all_constraints_violated.update(violated)
                projected, _ = _score_candidate(
                    revised_text,
                    dedup_skills,
                    jd_text,
                    config.threshold,
                    score_cache,
                    skill_overlap_weight=skill_w,
                    sbert_weight=sbert_w,
                )
                if projected > best_partial_score:
                    best_partial_score = projected
                    best_partial_edits = subset_list
                    best_partial_cost = total_cost
                continue

            # Score the revised resume
            projected_score, _ = _score_candidate(
                revised_text,
                dedup_skills,
                jd_text,
                config.threshold,
                score_cache,
                skill_overlap_weight=skill_w,
                sbert_weight=sbert_w,
            )

            # Track partial progress
            if projected_score > best_partial_score or (
                not best_partial_edits and projected_score >= best_partial_score
            ):
                best_partial_score = projected_score
                best_partial_edits = subset_list
                best_partial_cost = total_cost

            # Check threshold
            if projected_score >= config.threshold:
                if total_cost < best_feasible_cost:
                    best_feasible_edits = subset_list
                    best_feasible_cost = total_cost
                    best_feasible_score = projected_score
            else:
                all_constraints_violated.add("threshold")

    # ── Greedy cumulative fallback for multi-edit synergy ─────────────────
    used_greedy = False
    if best_feasible_edits is None and sorted_edits:
        greedy_edits = list(best_partial_edits)
        greedy_score = best_partial_score
        greedy_cost = best_partial_cost
        for edit in sorted_edits:
            if any(e is edit for e in greedy_edits):
                continue
            if not _passes_evidence_policy(edit):
                continue
            trial_edits = [*greedy_edits, edit]
            trial_text = _apply_edits(base_text, trial_edits)
            if _check_structural_constraints(base_text, trial_text, usable_facts):
                continue
            trial_score, _ = _score_candidate(
                trial_text,
                dedup_skills,
                jd_text,
                config.threshold,
                score_cache,
                skill_overlap_weight=skill_w,
                sbert_weight=sbert_w,
            )
            used_greedy = True
            if trial_score > greedy_score + 1e-6:
                greedy_edits = trial_edits
                greedy_score = trial_score
                greedy_cost = sum(e.edit_cost for e in greedy_edits)
                if greedy_score >= config.threshold:
                    best_feasible_edits = greedy_edits
                    best_feasible_cost = greedy_cost
                    best_feasible_score = greedy_score
                    break
        if best_feasible_edits is None and greedy_score > best_partial_score:
            best_partial_edits = greedy_edits
            best_partial_score = greedy_score
            best_partial_cost = greedy_cost

    # ── Minimality post-processing ─────────────────────────────────────────
    if best_feasible_edits is not None:
        best_feasible_edits = _apply_minimality(
            best_feasible_edits,
            base_text,
            dedup_skills,
            config,
            usable_facts,
            jd_text=jd_text,
            score_cache=score_cache,
        )
        best_feasible_cost = sum(e.edit_cost for e in best_feasible_edits)
        revised_text = _apply_edits(base_text, best_feasible_edits)
        best_feasible_score, _ = _score_candidate(
            revised_text,
            dedup_skills,
            jd_text,
            config.threshold,
            score_cache,
            skill_overlap_weight=skill_w,
            sbert_weight=sbert_w,
        )

    # Flush updated edit costs within caller's transaction boundary
    db.flush()

    search_evals = len(score_cache)
    # Bounded cardinality-first search does not prove global cost optimality unless
    # the entire power set fits inside max_size == 1 (or single-edit exact winner).
    is_optimal = (
        not budget_exhausted
        and not used_greedy
        and len(sorted_edits) <= 1
        and best_feasible_edits is not None
    )

    # ── Build result ───────────────────────────────────────────────────────
    if best_feasible_edits is not None:
        decision = "pass" if best_feasible_score >= config.threshold else "fail"
        return OptimizationResult(
            status="feasible",
            accepted_edits=best_feasible_edits,
            total_edit_cost=best_feasible_cost,
            projected_score=best_feasible_score,
            projected_decision=decision,
            search_evaluations=search_evals,
            search_budget=max_sbert_evals,
            is_globally_optimal=is_optimal,
            scoring_mode=scoring_mode,
        )

    # Infeasible
    partial = PartialResult(
        edits=best_partial_edits,
        total_edit_cost=best_partial_cost,
        projected_score=best_partial_score,
    )
    constraints_list = (
        sorted(all_constraints_violated) if all_constraints_violated else ["threshold"]
    )

    return OptimizationResult(
        status="infeasible",
        accepted_edits=[],
        total_edit_cost=0.0,
        projected_score=best_partial_score,
        projected_decision="fail",
        constraints_violated=constraints_list,
        partial_result=partial,
        search_evaluations=search_evals,
        search_budget=max_sbert_evals,
        is_globally_optimal=False,
        scoring_mode=scoring_mode,
    )


def _apply_minimality(
    edits: list[ProposedEdit],
    base_text: str,
    jd_skills: list[str],
    config: OptimizationConfig,
    usable_facts: list[CandidateFact],
    jd_text: str | None = None,
    score_cache: dict[str, float] | None = None,
) -> list[ProposedEdit]:
    """
    Remove any edit that is redundant while still crossing threshold (Req 6.1).

    Iterates over the accepted set in ascending cost order and removes any
    edit whose removal still leaves the threshold satisfied.
    """
    cache = score_cache if score_cache is not None else {}
    sorted_subset = sorted(edits, key=lambda e: e.edit_cost)
    minimal = list(sorted_subset)

    for edit in sorted_subset:
        candidate = [e for e in minimal if e is not edit]
        if not candidate:
            break
        revised = _apply_edits(base_text, candidate)
        score, _ = _score_candidate(
            revised,
            jd_skills,
            jd_text,
            config.threshold,
            cache,
            skill_overlap_weight=config.skill_overlap_weight,
            sbert_weight=config.sbert_weight,
        )
        violated = _check_structural_constraints(base_text, revised, usable_facts)
        if score >= config.threshold and not violated:
            minimal = candidate

    return minimal
