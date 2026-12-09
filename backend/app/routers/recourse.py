"""
API router for recourse generation, verification, and explanation.

    POST /api/recourse/generate                — generate and optimize proposed edits
    POST /api/recourse/{resume_version_id}/verify — verify all edits for a resume version
    PATCH /api/recourse/edits/{edit_id}/status — confirm or reject a Needs Confirmation edit

Requirements: 5.1–5.8, 6.1–6.7, 7.1–7.8, 8.1–8.6
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.exceptions import ResourceNotFoundError
from backend.app.response import error_response, success_response
from backend.app.schemas.analysis import (
    EditStatusUpdateRequest,
    EditStatusUpdateResponse,
    ExplanationCardResponse,
    VerificationReportResponse,
    VerifyResponse,
)
from backend.app.schemas.recourse import (
    AcceptRecourseRequest,
    AcceptRecourseResponse,
    PartialResult,
    RecourseGenerateRequest,
    RecourseGenerateResponse,
)
from backend.app.services import explanation_service as explanation_svc
from backend.app.services import export_service as export_svc
from backend.app.services import optimizer as optimizer_svc
from backend.app.services import recourse_engine
from backend.app.services import verifier as verifier_svc
from backend.app.services.ats_scorer import ScoringConfig

router = APIRouter(tags=["recourse"])


def _to_explanation_card_response(edit: object) -> ExplanationCardResponse:
    """Convert a ProposedEdit ORM instance into an ExplanationCardResponse."""
    card = explanation_svc.build_card(
        edit,  # type: ignore[arg-type]
        list(getattr(edit, "evidence_facts", [])),
        list(getattr(edit, "job_requirements", [])),
    )
    return ExplanationCardResponse.model_validate(card.model_dump())


@router.post("/recourse/generate")
async def generate_recourse(
    body: RecourseGenerateRequest,
    db: Session = Depends(get_db),
) -> dict:  # type: ignore[type-arg]
    """
    Generate and optimize counterfactual recourse edits.

    1. Calls the recourse engine to produce ProposedEdit candidates
    2. Calls the optimizer to select the minimal-cost feasible subset
    3. Returns either a feasible recourse set or an infeasible response
       with partial_result and constraints_violated.
    """
    # ── Generate edit candidates ──────────────────────────────────────────
    edits, status, infeasible_reason, infeasible_detail = recourse_engine.generate(
        db=db,
        resume_version_id=body.resume_version_id,
        job_description_id=body.job_description_id,
    )

    if status == "infeasible":
        recourse_id = uuid.uuid4()
        response = RecourseGenerateResponse(
            recourse_id=recourse_id,
            status="infeasible",
            reason=infeasible_reason,
            detail=infeasible_detail,
            constraints_violated=["threshold"],
            partial_result=PartialResult(
                edits=[],
                total_edit_cost=0.0,
                projected_score=0.0,
            ),
        )
        return success_response(response.model_dump(mode="json"), status_code=201)  # type: ignore[return-value]

    # ── Fetch supporting data for optimizer ───────────────────────────────
    from sqlalchemy import select

    from backend.app.models.candidate_fact import CandidateFact
    from backend.app.models.enums import VerificationStatus
    from backend.app.models.job_requirement import JobRequirement
    from backend.app.models.resume_version import ResumeVersion

    resume_version = db.get(ResumeVersion, body.resume_version_id)
    if resume_version is None:
        return error_response("NOT_FOUND", "ResumeVersion not found.", status_code=404)  # type: ignore[return-value]

    candidate_id = resume_version.original_resume.candidate_id
    usable_facts = list(
        db.execute(
            select(CandidateFact).where(
                CandidateFact.candidate_id == candidate_id,
                CandidateFact.verification_status != VerificationStatus.UNSUPPORTED,
            )
        ).scalars().all()
    )

    jd_requirements = list(
        db.execute(
            select(JobRequirement).where(
                JobRequirement.job_description_id == body.job_description_id
            )
        ).scalars().all()
    )

    jd_skills = [
        skill
        for req in jd_requirements
        for skill in req.normalized_skills
    ]

    # ── Run optimizer ─────────────────────────────────────────────────────
    config = body.optimization_config
    opt_result = optimizer_svc.optimize(
        db=db,
        edits=edits,
        resume_version=resume_version,
        usable_facts=usable_facts,
        jd_requirement_skills=jd_skills,
        config=config,
    )

    recourse_id = uuid.uuid4()

    if opt_result.status == "infeasible":
        # Build partial result
        partial_edits = [
            _to_explanation_card_response(e)
            for e in (opt_result.partial_result.edits if opt_result.partial_result else [])
        ]
        partial = PartialResult(
            edits=partial_edits,
            total_edit_cost=(
                opt_result.partial_result.total_edit_cost if opt_result.partial_result else 0.0
            ),
            projected_score=(
                opt_result.partial_result.projected_score if opt_result.partial_result else 0.0
            ),
        )
        response = RecourseGenerateResponse(
            recourse_id=recourse_id,
            status="infeasible",
            reason="threshold",
            detail=(
                "No subset of edits could cross the ATS threshold "
                "while satisfying all constraints."
            ),
            constraints_violated=opt_result.constraints_violated,
            partial_result=partial,
        )
        return success_response(response.model_dump(mode="json"), status_code=201)  # type: ignore[return-value]

    # ── Build feasible response ───────────────────────────────────────────
    accepted_edit_responses = [
        _to_explanation_card_response(e)
        for e in opt_result.accepted_edits
    ]

    response = RecourseGenerateResponse(
        recourse_id=recourse_id,
        status="feasible",
        accepted_edits=accepted_edit_responses,
        total_edit_cost=opt_result.total_edit_cost,
        projected_score=opt_result.projected_score,
        projected_decision=opt_result.projected_decision,  # type: ignore[arg-type]
    )
    return success_response(response.model_dump(mode="json"), status_code=201)  # type: ignore[return-value]


# ── POST /api/recourse/{resume_version_id}/verify ─────────────────────────────

@router.post("/recourse/{resume_version_id}/verify")
async def verify_recourse(
    resume_version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:  # type: ignore[type-arg]
    """
    Verify all ProposedEdits for a given ResumeVersion.

    Runs the 4-step verification pipeline (span match, entity check, NLI
    entailment, optional LLM advisory) on every edit linked to the
    resume version, persists the assigned status, and returns one
    VerificationReport per edit.

    Requirements: 7.1–7.8
    """
    try:
        reports = verifier_svc.verify_batch(
            db=db,
            resume_version_id=resume_version_id,
            llm_config=None,  # LLM advisory disabled by default
        )
        db.commit()
    except ResourceNotFoundError as exc:
        db.rollback()
        return error_response("NOT_FOUND", exc.message, status_code=404)  # type: ignore[return-value]

    report_responses = [
        VerificationReportResponse(
            edit_id=r.edit_id,
            methods_used=r.methods_used,
            evidence_fact_ids=r.evidence_fact_ids,
            assigned_status=r.assigned_status,
            entailment_score=r.entailment_score,
            rationale=r.rationale,
        )
        for r in reports
    ]

    response = VerifyResponse(
        resume_version_id=resume_version_id,
        verification_reports=report_responses,
    )
    return success_response(response.model_dump(mode="json"))  # type: ignore[return-value]


# ── PATCH /api/recourse/edits/{edit_id}/status ────────────────────────────────

@router.patch("/recourse/edits/{edit_id}/status")
async def update_edit_status(
    edit_id: uuid.UUID,
    body: EditStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> dict:  # type: ignore[type-arg]
    """
    Confirm or reject a Needs Confirmation ProposedEdit.

    - confirm → Needs Confirmation → Supported   (Req 8.5)
    - reject  → Needs Confirmation → Unsupported (Req 8.6; no regeneration)

    Requirements: 8.5, 8.6
    """
    try:
        if body.action == "confirm":
            edit = explanation_svc.confirm_edit(db=db, edit_id=edit_id)
        else:
            edit = explanation_svc.reject_edit(db=db, edit_id=edit_id)
        db.commit()
        db.refresh(edit)
    except ResourceNotFoundError as exc:
        db.rollback()
        return error_response("NOT_FOUND", exc.message, status_code=404)  # type: ignore[return-value]
    except ValueError as exc:
        db.rollback()
        return error_response("INVALID_REQUEST", str(exc), status_code=422)  # type: ignore[return-value]

    status_val = (
        edit.verification_status.value
        if hasattr(edit.verification_status, "value")
        else str(edit.verification_status)
    )

    response = EditStatusUpdateResponse(
        edit_id=edit.id,
        verification_status=status_val,
        action_applied=body.action,
    )
    return success_response(response.model_dump(mode="json"))  # type: ignore[return-value]


# ── POST /api/recourse/{resume_version_id}/accept ─────────────────────────────

@router.post("/recourse/{resume_version_id}/accept")
async def accept_recourse(
    resume_version_id: uuid.UUID,
    body: AcceptRecourseRequest,
    db: Session = Depends(get_db),
) -> dict:  # type: ignore[type-arg]
    """
    Accept selected counterfactual edits, create a new ResumeVersion (v2+),
    re-score it against the job description, and return download URLs.

    Requirements: 9.1–9.6
    """
    try:
        cfg = ScoringConfig(
            skill_overlap_weight=body.skill_overlap_weight,
            sbert_weight=body.sbert_weight,
            threshold=body.threshold,
            sbert_model_name="all-MiniLM-L6-v2",
        )
    except ValueError as exc:
        return error_response("INVALID_REQUEST", str(exc), status_code=422)  # type: ignore[return-value]

    try:
        new_version, experiment_run = export_svc.accept_recourse(
            db=db,
            resume_version_id=resume_version_id,
            accepted_edit_ids=body.accepted_edit_ids,
            job_description_id=body.job_description_id,
            baseline_method=body.baseline_method,
            random_seed=body.random_seed,
            scoring_config=cfg,
        )
    except ResourceNotFoundError as exc:
        db.rollback()
        return error_response("NOT_FOUND", exc.message, status_code=404)  # type: ignore[return-value]
    except RuntimeError as exc:
        db.rollback()
        return error_response("SBERT_FAILURE", str(exc), status_code=502)  # type: ignore[return-value]

    raw_decision = new_version.decision
    if raw_decision is None:
        decision_str: str | None = None
    elif hasattr(raw_decision, "value"):
        decision_str = raw_decision.value
    else:
        decision_str = str(raw_decision)
    response = AcceptRecourseResponse(
        resume_version_id=new_version.id,
        version_number=new_version.version_number,
        content=new_version.content,
        ats_score=new_version.ats_score,
        decision=decision_str,  # type: ignore[arg-type]
        experiment_run_id=experiment_run.id if experiment_run is not None else None,
        download_urls={
            "txt": f"/api/resumes/versions/{new_version.id}/download?format=txt",
            "pdf": f"/api/resumes/versions/{new_version.id}/download?format=pdf",
        },
    )
    return success_response(response.model_dump(mode="json"), status_code=201)
