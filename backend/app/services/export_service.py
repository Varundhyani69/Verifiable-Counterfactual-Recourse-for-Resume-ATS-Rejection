"""
Resume Export Service.

Applies accepted ProposedEdits to a baseline ResumeVersion to create an
immutable new ResumeVersion (version_number = prior_max + 1), generates
downloadable plain-text (.txt) and PDF (.pdf) bytes, and logs an
append-only ExperimentRun when a job description is linked.

Requirements: 9.1–9.6
"""

from __future__ import annotations

import io
import uuid
from typing import Literal
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.exceptions import AppError, ResourceNotFoundError
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import VerificationStatus
from backend.app.models.experiment_run import ExperimentRun
from backend.app.models.job_description import JobDescription
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion
from backend.app.schemas.experiment import ExperimentRunCreate, GroundingMetrics
from backend.app.services import experiment_logger
from backend.app.services.ats_scorer import ScoringConfig
from backend.app.services.ats_scorer import score as ats_score
from backend.app.services.optimizer import _apply_edits


class ExportFailedError(AppError):
    """Raised when .txt or .pdf export serialization fails."""

    def __init__(self, detail: str) -> None:
        super().__init__(code="EXPORT_FAILED", message=detail, http_status=500)


def apply_edits(
    *,
    db: Session,
    base_version: ResumeVersion,
    accepted_edits: list[ProposedEdit],
    ats_score_val: float | None = None,
    decision_val: Literal["pass", "fail"] | None = None,
) -> ResumeVersion:
    """
    Apply *accepted_edits* to *base_version* without mutating the original
    ResumeDocument or baseline ResumeVersion (Req 9.1, 9.2).
    """
    revised_text = _apply_edits(base_version.content, accepted_edits)

    max_version: int | None = db.execute(
        select(func.max(ResumeVersion.version_number)).where(
            ResumeVersion.original_resume_id == base_version.original_resume_id
        )
    ).scalar()
    next_version = (max_version or 0) + 1

    new_version = ResumeVersion(
        id=uuid.uuid4(),
        original_resume_id=base_version.original_resume_id,
        version_number=next_version,
        content=revised_text,
        ats_score=ats_score_val,
        decision=decision_val,
    )
    db.add(new_version)
    db.commit()
    db.refresh(new_version)
    return new_version


def export_txt(version: ResumeVersion) -> bytes:
    """Serialize a ResumeVersion's content to UTF-8 plain-text bytes (Req 9.4)."""
    try:
        return version.content.encode("utf-8")
    except Exception as exc:
        raise ExportFailedError(f"Failed to serialize resume to TXT: {exc}") from exc


def export_pdf(version: ResumeVersion) -> bytes:
    """Serialize a ResumeVersion's content to PDF bytes via reportlab (Req 9.4)."""
    try:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=letter,
            leftMargin=54,
            rightMargin=54,
            topMargin=54,
            bottomMargin=54,
        )
        styles = getSampleStyleSheet()
        body_style = styles["Normal"]
        body_style.fontSize = 10
        body_style.leading = 14

        story = []
        for raw_line in version.content.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                story.append(Spacer(1, 8))
            else:
                story.append(Paragraph(escape(stripped), body_style))

        if not story:
            story.append(Paragraph("", body_style))

        doc.build(story)
        return buffer.getvalue()
    except Exception as exc:
        raise ExportFailedError(f"Failed to serialize resume to PDF: {exc}") from exc


def _compute_grounding_metrics(
    *,
    db: Session,
    base_version: ResumeVersion,
    all_edits: list[ProposedEdit],
    accepted_edits: list[ProposedEdit],
    revised_text: str,
) -> GroundingMetrics:
    """Compute grounding, unsupported claim, and fact preservation rates in [0, 1]."""
    if accepted_edits:
        grounded = sum(
            1
            for e in accepted_edits
            if _status_str(e)
            in (
                VerificationStatus.SUPPORTED.value,
                VerificationStatus.PARTIALLY_SUPPORTED.value,
            )
        )
        evidence_grounding_rate = grounded / len(accepted_edits)
    else:
        evidence_grounding_rate = 1.0

    if all_edits:
        unsupported = sum(
            1
            for e in all_edits
            if _status_str(e) == VerificationStatus.UNSUPPORTED.value
        )
        unsupported_claim_rate = unsupported / len(all_edits)
    else:
        unsupported_claim_rate = 0.0

    candidate_id = base_version.original_resume.candidate_id
    facts = list(
        db.execute(
            select(CandidateFact).where(CandidateFact.candidate_id == candidate_id)
        )
        .scalars()
        .all()
    )
    if facts:
        rev_lower = revised_text.lower()
        preserved = 0
        for fact in facts:
            tokens = [t for t in fact.claim_text.lower().split() if len(t) > 2]
            if not tokens:
                preserved += 1
                continue
            found = sum(1 for t in tokens if t in rev_lower)
            if found / len(tokens) >= 0.6:
                preserved += 1
        fact_preservation_rate = preserved / len(facts)
    else:
        fact_preservation_rate = 1.0

    return GroundingMetrics(
        evidence_grounding_rate=min(1.0, max(0.0, evidence_grounding_rate)),
        unsupported_claim_rate=min(1.0, max(0.0, unsupported_claim_rate)),
        original_fact_preservation_rate=min(1.0, max(0.0, fact_preservation_rate)),
    )


def _status_str(edit: ProposedEdit) -> str:
    return (
        edit.verification_status.value
        if hasattr(edit.verification_status, "value")
        else str(edit.verification_status)
    )


def accept_recourse(
    *,
    db: Session,
    resume_version_id: uuid.UUID,
    accepted_edit_ids: list[uuid.UUID],
    job_description_id: uuid.UUID | None = None,
    baseline_method: str = "proposed",
    random_seed: int | None = None,
    scoring_config: ScoringConfig | None = None,
) -> tuple[ResumeVersion, ExperimentRun | None]:
    """
    Accept a set of ProposedEdits, create a new ResumeVersion, re-score it,
    and log an append-only ExperimentRun when *job_description_id* is provided.
    """
    base_version = db.get(ResumeVersion, resume_version_id)
    if base_version is None:
        raise ResourceNotFoundError("ResumeVersion", str(resume_version_id))

    all_version_edits = list(
        db.execute(
            select(ProposedEdit).where(
                ProposedEdit.resume_version_id == resume_version_id
            )
        )
        .scalars()
        .all()
    )
    edits_by_id = {e.id: e for e in all_version_edits}

    accepted_edits: list[ProposedEdit] = []
    for edit_id in accepted_edit_ids:
        edit = edits_by_id.get(edit_id)
        if edit is None:
            raise ResourceNotFoundError("ProposedEdit", str(edit_id))
        accepted_edits.append(edit)

    revised_text = _apply_edits(base_version.content, accepted_edits)
    cfg = scoring_config or ScoringConfig(
        skill_overlap_weight=0.5,
        sbert_weight=0.5,
        threshold=0.5,
        sbert_model_name="all-MiniLM-L6-v2",
    )

    jd: JobDescription | None = None
    if job_description_id is not None:
        jd = db.get(JobDescription, job_description_id)
        if jd is None:
            raise ResourceNotFoundError("JobDescription", str(job_description_id))
        score_res = ats_score(
            resume_text=revised_text,
            jd_text=jd.raw_text,
            config=cfg,
        )
        final_score = score_res.total_score
        final_decision: Literal["pass", "fail"] = score_res.decision
    else:
        base_score = float(base_version.ats_score or 0.0)
        final_score = min(
            1.0, max(0.0, base_score + sum(e.score_contribution for e in accepted_edits))
        )
        final_decision = "pass" if final_score >= cfg.threshold else "fail"

    new_version = apply_edits(
        db=db,
        base_version=base_version,
        accepted_edits=accepted_edits,
        ats_score_val=final_score,
        decision_val=final_decision,
    )

    experiment_run: ExperimentRun | None = None
    if jd is not None:
        grounding = _compute_grounding_metrics(
            db=db,
            base_version=base_version,
            all_edits=all_version_edits,
            accepted_edits=accepted_edits,
            revised_text=revised_text,
        )
        original_score = float(base_version.ats_score or 0.0)
        raw_decision = base_version.decision
        if raw_decision is None:
            original_decision = "pass" if original_score >= cfg.threshold else "fail"
        elif hasattr(raw_decision, "value"):
            original_decision = raw_decision.value
        else:
            original_decision = str(raw_decision)
        decision_flipped = original_decision == "fail" and final_decision == "pass"

        payload = ExperimentRunCreate(
            resume_id=base_version.original_resume_id,
            job_description_id=jd.id,
            model_configuration={
                "sbert_model": cfg.sbert_model_name,
                "ats_skill_weight": cfg.skill_overlap_weight,
                "ats_sbert_weight": cfg.sbert_weight,
                "threshold": cfg.threshold,
            },
            baseline_method=baseline_method,
            original_score=original_score,
            final_score=final_score,
            threshold=cfg.threshold,
            decision_flipped=decision_flipped,
            total_edit_cost=sum(e.edit_cost for e in accepted_edits),
            grounding_metrics=grounding,
            random_seed=random_seed,
            edit_ids=[e.id for e in all_version_edits],
        )
        experiment_run = experiment_logger.create_run(db=db, payload=payload)

    return new_version, experiment_run
