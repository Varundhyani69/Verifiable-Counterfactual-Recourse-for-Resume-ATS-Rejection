"""
Evidence extractor service.

Uses spaCy NER pipeline to extract discrete candidate facts from resume text.
Each extracted fact is classified into one of 6 claim types and stored with
``verification_status = "Needs Confirmation"`` (Req 3.3).

Triggered automatically on successful ingestion (Task 5).

Public API:
    extract(db, resume) → list[CandidateFact]

Requirements: 3.1, 3.2, 3.3
"""

from __future__ import annotations

import os
import re
from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import ClaimType, VerificationStatus
from backend.app.models.resume_document import ResumeDocument

# ── spaCy model config ────────────────────────────────────────────────────────

SPACY_MODEL: str = os.environ.get("SPACY_MODEL", "en_core_web_sm")

# ── Entity-label → ClaimType mapping ─────────────────────────────────────────
# spaCy NER labels mapped to our domain claim types.
# Labels not in this map are silently skipped.
_LABEL_TO_CLAIM_TYPE: dict[str, ClaimType] = {
    # Technical / domain skills
    "SKILL": ClaimType.SKILL,
    "PRODUCT": ClaimType.SKILL,
    "LANGUAGE": ClaimType.SKILL,
    # Work experience & organizations
    "ORG": ClaimType.EXPERIENCE,
    "WORK_OF_ART": ClaimType.PROJECT,
    # Certifications
    "CERT": ClaimType.CERTIFICATION,
    # Dates, events, and quantities (used as experience markers)
    "DATE": ClaimType.EXPERIENCE,
    "EVENT": ClaimType.ACHIEVEMENT,
    # Cardinal numbers / percentages often signal achievements
    "CARDINAL": ClaimType.ACHIEVEMENT,
    "PERCENT": ClaimType.ACHIEVEMENT,
    "MONEY": ClaimType.ACHIEVEMENT,
    "QUANTITY": ClaimType.ACHIEVEMENT,
    # Catch-all for unrecognised entities that still carry signal
    "GPE": ClaimType.EXPERIENCE,       # geo-political entities → experience location
    "NORP": ClaimType.EXPERIENCE,      # nationalities / groups
    "FAC": ClaimType.PROJECT,          # facilities / buildings
    "LOC": ClaimType.EXPERIENCE,       # locations
    "LAW": ClaimType.CERTIFICATION,    # laws / regulations
    "ORDINAL": ClaimType.ACHIEVEMENT,  # ordinal numbers
}

# ── Keyword-based extraction patterns ────────────────────────────────────────
# These simple heuristics augment spaCy NER for resume-specific claim types
# that standard NER models often miss.

_SKILL_KEYWORDS: set[str] = {
    "python", "py", "java", "javascript", "js", "typescript", "ts",
    "c++", "c#", "go", "rust",
    "sql", "nosql", "mongodb", "postgresql", "postgres", "mysql", "redis",
    "docker", "kubernetes", "k8s", "aws", "azure", "gcp",
    "react", "angular", "vue", "node", "node.js",
    "flask", "django", "fastapi", "spring", "tensorflow", "pytorch", "pandas",
    "numpy", "scikit-learn", "machine learning", "deep learning", "nlp",
    "data science", "devops", "ci/cd", "agile", "scrum", "git", "linux",
    "html", "css", "rest", "graphql", "microservices", "api",
}


def _contains_keyword(text_lower: str, keyword: str) -> bool:
    """Return True if *keyword* occurs as a standalone token/phrase (avoids substring hits)."""
    return bool(re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", text_lower))

_RESPONSIBILITY_KEYWORDS: set[str] = {
    "managed", "led", "developed", "designed", "implemented", "maintained",
    "coordinated", "supervised", "directed", "oversaw", "executed",
    "delivered", "architected", "built", "created", "established",
    "mentored", "trained", "collaborated", "facilitated",
}

_ACHIEVEMENT_KEYWORDS: set[str] = {
    "increased", "decreased", "reduced", "improved", "achieved", "awarded",
    "recognized", "promoted", "published", "patented", "launched",
    "exceeded", "surpassed", "generated", "saved", "optimized",
}

_CERTIFICATION_KEYWORDS: set[str] = {
    "certified", "certification", "certificate", "licensed", "accredited",
    "diploma", "credential",
}


def _get_nlp() -> Any:
    """Load spaCy model lazily via shared ml_models registry."""
    from backend.app.services.ml_models import get_spacy_model

    return get_spacy_model(SPACY_MODEL)


# ── Public API ────────────────────────────────────────────────────────────────


def extract(*, db: Session, resume: ResumeDocument) -> list[CandidateFact]:
    """
    Extract candidate facts from a resume document's text.

    Uses spaCy NER to identify entities and classify them into 6 claim types.
    Augments NER with keyword-based heuristics for resume-specific patterns.

    Every extracted fact gets:
        - verification_status = "Needs Confirmation"
        - original_claim_text = claim_text (immutable after creation)
        - source_span = {start, end} from spaCy token character positions

    Args:
        db: Active database session.
        resume: The ResumeDocument to extract from.

    Returns:
        List of persisted CandidateFact instances.
    """
    nlp = _get_nlp()
    text = resume.extracted_text
    doc = nlp(text)

    facts: list[CandidateFact] = []
    seen_spans: set[tuple[int, int]] = set()

    heading_words = {
        "summary", "objective", "experience", "work experience",
        "education", "skills", "technical skills", "projects",
        "certifications", "achievements", "awards", "publications",
    }

    # ── NER-based extraction ──────────────────────────────────────────────
    for ent in doc.ents:
        claim_type = _LABEL_TO_CLAIM_TYPE.get(ent.label_)
        if claim_type is None:
            continue

        claim_text = ent.text.strip()
        if not claim_text:
            continue
        # Skip standalone section headings, pure short numbers, and bare year-range strings
        if claim_text.lower().rstrip(":") in heading_words:
            continue
        if ent.label_ == "CARDINAL" and claim_text.isdigit() and len(claim_text) <= 4:
            continue
        if ent.label_ == "DATE" and re.fullmatch(
            r"\d{4}(?:\s*[–—-]\s*(?:\d{4}|present|current))?",
            claim_text,
            flags=re.IGNORECASE,
        ):
            continue

        span_key = (ent.start_char, ent.end_char)
        if span_key in seen_spans:
            continue
        seen_spans.add(span_key)

        fact = CandidateFact(
            candidate_id=resume.candidate_id,
            claim_text=claim_text,
            original_claim_text=claim_text,
            claim_type=claim_type,
            source_document_id=resume.id,
            source_span={"start": ent.start_char, "end": ent.end_char},
            verification_status=VerificationStatus.NEEDS_CONFIRMATION,
            metadata_={},
        )
        facts.append(fact)

    # ── Keyword-based extraction (line / sentence level) ──────────────────

    for sent in doc.sents:
        for line_match in re.finditer(r"[^\n]+", sent.text):
            raw_line = line_match.group()
            stripped_left = len(raw_line) - len(raw_line.lstrip())
            stripped_right = len(raw_line) - len(raw_line.rstrip())
            abs_start = sent.start_char + line_match.start() + stripped_left
            abs_end = sent.start_char + line_match.end() - stripped_right
            if abs_end <= abs_start:
                continue

            sent_text = text[abs_start:abs_end]
            sent_lower = sent_text.lower()
            if sent_lower.rstrip(":") in heading_words:
                continue

            keyword_groups: tuple[tuple[set[str], ClaimType], ...] = (
                (_SKILL_KEYWORDS, ClaimType.SKILL),
                (_RESPONSIBILITY_KEYWORDS, ClaimType.RESPONSIBILITY),
                (_ACHIEVEMENT_KEYWORDS, ClaimType.ACHIEVEMENT),
                (_CERTIFICATION_KEYWORDS, ClaimType.CERTIFICATION),
            )
            for keywords, kw_claim_type in keyword_groups:
                for kw in keywords:
                    if _contains_keyword(sent_lower, kw):
                        span_key = (abs_start, abs_end)
                        if span_key not in seen_spans:
                            seen_spans.add(span_key)
                            fact = CandidateFact(
                                candidate_id=resume.candidate_id,
                                claim_text=sent_text,
                                original_claim_text=sent_text,
                                claim_type=kw_claim_type,
                                source_document_id=resume.id,
                                source_span={"start": abs_start, "end": abs_end},
                                verification_status=VerificationStatus.NEEDS_CONFIRMATION,
                                metadata_={"keyword": kw},
                            )
                            facts.append(fact)
                        break  # one match per line is enough

    # ── Persist ───────────────────────────────────────────────────────────
    if facts:
        db.add_all(facts)
        db.commit()
        for fact in facts:
            db.refresh(fact)

    return facts
