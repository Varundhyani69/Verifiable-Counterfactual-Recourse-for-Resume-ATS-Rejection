"""
ATS Scorer service.

Produces a deterministic, configurable [0.0, 1.0] score from a resume
text + job description text pair using two components:
  1. Skill overlap  — Jaccard similarity of extracted skill token sets
  2. Semantic similarity — cosine similarity of Sentence-BERT embeddings

The SBERT model is loaded once at import time (lazy) and reused for every
request so results are deterministic given identical inputs.

Public API:
    score(resume_text, jd_text, config) → ScoreResult

Requirements: 4.1–4.9
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

logger = logging.getLogger(__name__)

# ── ATS disclosure string (Req 4.9) ──────────────────────────────────────────

DISCLOSURE = (
    "This score is produced by a simulated model and does not predict any "
    "employer's hiring decision."
)

def _get_sbert(model_name: str) -> Any:
    """
    Load the SBERT model once and reuse it via shared ml_models registry.

    Raises RuntimeError (→ 502) when the model cannot be loaded.
    """
    from backend.app.services.ml_models import get_sbert_model

    try:
        return get_sbert_model(model_name)
    except Exception as exc:  # pragma: no cover
        logger.warning("SBERT model load failed (%s): %s", model_name, type(exc).__name__)
        raise RuntimeError(
            f"Failed to load SBERT model '{model_name}': {exc}"
        ) from exc


# ── Pydantic data models ──────────────────────────────────────────────────────


class ScoringConfig(BaseModel):
    """
    Configurable weights and threshold for the ATS scorer.

    skill_overlap_weight + sbert_weight must equal 1.0 (±1e-9).
    threshold must be in [0.0, 1.0].
    """

    skill_overlap_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    sbert_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    sbert_model_name: str = Field(default="all-MiniLM-L6-v2")

    @model_validator(mode="after")
    def weights_must_sum_to_one(self) -> ScoringConfig:
        total = self.skill_overlap_weight + self.sbert_weight
        if abs(total - 1.0) > 1e-9:
            raise ValueError(
                f"skill_overlap_weight + sbert_weight must equal 1.0; got {total:.9f}."
            )
        return self


class ScoreResult(BaseModel):
    """
    Full scoring output returned by the ATS scorer.

    decision is "pass" iff total_score >= threshold.
    """

    total_score: float
    skill_overlap_score: float
    semantic_similarity_score: float
    weights: dict[str, float]
    threshold: float
    decision: Literal["pass", "fail"]
    disclosure: str = DISCLOSURE
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    gap_to_threshold: float = 0.0
    score_summary: str = ""


# ── Skill extraction ─────────────────────────────────────────────────────────


_COMPOSITE_TECH_RE = re.compile(
    r"(?<!\w)(?:"
    r"natural language processing|google cloud platform|object-oriented programming|"
    r"machine learning|deep learning|microsoft azure|spring boot|data science|"
    r"rest apis?|power bi|scikit-learn|node\.js|vue\.js|asp\.net|\.net|ci/cd|"
    r"c\+\+|c#|(?<![\w.])c(?![\w+#])"
    r")(?!\w)",
    re.IGNORECASE,
)

_CANONICAL_COMPOSITE_ALIASES: dict[str, str] = {
    "rest apis": "rest api",
}


def _extract_skill_tokens(text: str) -> set[str]:
    """
    Return a set of normalised, lower-cased skill/domain tokens from *text*.

    Preserves multi-word & composite technical terms (``Machine Learning``,
    ``Data Science``, ``Power BI``, ``C``, ``C++``, ``C#``, ``CI/CD``,
    ``Node.js``) and filters out stopwords, pure numbers/years/percentages,
    and generic job-ad/resume prose filler so Jaccard skill overlap reflects
    actual technical alignment without false equivalences.
    """
    _STOPWORDS = {
        "and", "or", "the", "a", "an", "in", "of", "to", "for", "with",
        "on", "at", "by", "is", "are", "was", "were", "be", "been",
        "have", "has", "had", "do", "does", "did", "will", "would",
        "should", "could", "may", "might", "must", "shall",
        "not", "no", "nor", "but", "yet", "so", "if", "as", "than",
        "that", "this", "it", "its", "we", "you", "they", "their",
        "our", "my", "your", "i", "he", "she", "from", "up", "about",
        "into", "through", "during", "experience", "years", "year",
        "knowledge", "understanding", "ability", "skills", "skill",
        "work", "working", "strong", "good", "excellent", "proficiency",
        "proven", "background", "hands", "including", "plus",
        "required", "preferred", "qualifications", "qualification",
        "requirements", "requirement", "responsibilities", "responsibility",
        "summary", "candidate", "position", "role", "company",
        "desired", "nice", "etc", "looking", "using", "based", "cross",
        "functional", "workflows", "workflow", "internal", "teams", "team",
        "developer", "engineer", "engineering", "software", "senior", "junior",
        "lead", "production", "services", "service", "systems", "system",
        "pipelines", "pipeline", "solutions", "platforms", "platform",
        "applications", "application", "projects", "project", "tools", "tooling",
        "built", "build", "building", "developed", "develop", "developing",
        "created", "create", "creating", "designed", "design", "designing",
        "implemented", "implement", "implementing", "maintained", "maintain",
        "maintaining", "managed", "manage", "managing", "operated", "operate",
        "operating", "deployed", "deploy", "deploying", "delivered", "deliver",
        "delivering", "automated", "automate", "automating",
    }
    tokens: set[str] = set()
    for match in _COMPOSITE_TECH_RE.finditer(text):
        norm = re.sub(r"\s+", " ", match.group(0).lower().strip())
        tokens.add(_CANONICAL_COMPOSITE_ALIASES.get(norm, norm))
    cleaned = _COMPOSITE_TECH_RE.sub(" ", text)

    for raw in re.split(r"[\s,;:()\[\]/{}\-+–—]", cleaned):
        token = raw.strip(".,;:()\"'–—").lower()
        if len(token) < 2 or token in _STOPWORDS:
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?%?", token):
            continue
        tokens.add(token)
    return tokens


# ── Scoring sub-components ────────────────────────────────────────────────────


def analyze_skill_alignment(
    resume_text: str,
    jd_text: str,
) -> tuple[float, list[str], list[str]]:
    """
    Compute Jaccard skill overlap and return ``(score, matched, missing)``.

    ``matched`` and ``missing`` are deterministically sorted lists of
    extracted skill/domain tokens to power explainable ATS diagnostics.
    """
    resume_skills = _extract_skill_tokens(resume_text)
    jd_skills = _extract_skill_tokens(jd_text)
    union = resume_skills | jd_skills
    if not union:
        return 0.0, [], []
    matched = sorted(resume_skills & jd_skills)
    missing = sorted(jd_skills - resume_skills)
    return len(matched) / len(union), matched, missing


def _skill_overlap(resume_text: str, jd_text: str) -> float:
    """
    Jaccard similarity between resume and JD skill token sets.

    |intersection| / |union|  →  [0.0, 1.0]
    Returns 0.0 when both sets are empty.
    """
    overlap, _, _ = analyze_skill_alignment(resume_text, jd_text)
    return overlap


def _semantic_similarity(
    resume_text: str,
    jd_text: str,
    model_name: str,
) -> float:
    """
    Cosine similarity between SBERT embeddings of resume and JD texts.

    Returns a value in [0.0, 1.0].
    Raises RuntimeError if the model fails to produce an embedding.
    """
    from backend.app.services.ml_models import cosine_similarity_cached

    model = _get_sbert(model_name)
    try:
        return cosine_similarity_cached(model, resume_text, jd_text)
    except Exception as exc:  # pragma: no cover
        logger.warning(
            "SBERT embedding inference failed (%s): %s", model_name, type(exc).__name__
        )
        raise RuntimeError(
            f"SBERT model failed to produce an embedding: {exc}"
        ) from exc


# ── Public API ────────────────────────────────────────────────────────────────


def score(
    resume_text: str,
    jd_text: str,
    config: ScoringConfig,
) -> ScoreResult:
    """
    Compute a weighted ATS score for a resume against a job description.

    Args:
        resume_text: Full text of the resume (any version).
        jd_text:     Full text of the job description.
        config:      ScoringConfig with weights, threshold, and model name.

    Returns:
        ScoreResult with total_score, sub-scores, decision, and disclosure.

    Raises:
        RuntimeError: When the SBERT model fails to produce an embedding
                      (caller should convert to HTTP 502).

    Requirements: 4.1–4.9
    """
    overlap, matched, missing = analyze_skill_alignment(resume_text, jd_text)
    semantic = _semantic_similarity(resume_text, jd_text, config.sbert_model_name)

    total = (
        config.skill_overlap_weight * overlap
        + config.sbert_weight * semantic
    )
    # Clamp to [0.0, 1.0] (floating-point safety)
    total = max(0.0, min(1.0, total))

    decision: Literal["pass", "fail"] = "pass" if total >= config.threshold else "fail"
    gap = max(0.0, config.threshold - total)

    if decision == "pass":
        summary = (
            f"Cleared the {config.threshold:.0%} threshold at {total:.1%} "
            f"(Skill Overlap {overlap:.1%} · Semantic Similarity {semantic:.1%}; "
            f"{len(matched)} matched JD keywords)."
        )
    else:
        top_missing = ", ".join(missing[:5]) if missing else "none detected"
        summary = (
            f"{gap:.1%} below the {config.threshold:.0%} threshold "
            f"(Skill Overlap {overlap:.1%} · Semantic Similarity {semantic:.1%}). "
            f"Top missing JD terms: {top_missing}."
        )

    return ScoreResult(
        total_score=total,
        skill_overlap_score=overlap,
        semantic_similarity_score=semantic,
        weights={
            "skill_overlap": config.skill_overlap_weight,
            "sbert": config.sbert_weight,
        },
        threshold=config.threshold,
        decision=decision,
        disclosure=DISCLOSURE,
        matched_skills=matched,
        missing_skills=missing,
        gap_to_threshold=round(gap, 4),
        score_summary=summary,
    )
