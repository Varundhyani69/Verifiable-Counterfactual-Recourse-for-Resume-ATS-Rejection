"""
API router for recourse generation, verification, explanation, and acceptance.

    POST  /api/recourse/generate                    — generate and optimize proposed edits
    POST  /api/recourse/{resume_version_id}/verify  — verify all edits for a resume version
    PATCH /api/recourse/edits/{edit_id}/status      — confirm or reject a Needs Confirmation edit
    POST  /api/recourse/{resume_version_id}/accept  — apply accepted edits and create new version

Requirements: 5.1–5.8, 6.1–6.7, 7.1–7.8, 8.1–8.6, 9.1–9.6
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.exceptions import ResourceNotFoundError
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import ATSDecision, VerificationStatus
from backend.app.models.job_description import JobDescription
from backend.app.models.job_requirement import JobRequirement
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_document import ResumeDocument
from backend.app.models.resume_version import ResumeVersion
from backend.app.response import error_response, success_response
from backend.app.schemas.analysis import (
    EditStatusUpdateRequest,
    EditStatusUpdateResponse,
    VerificationReportResponse,
    VerifyResponse,
)
from backend.app.schemas.experiment import ExperimentRunCreate, GroundingMetrics
from backend.app.schemas.recourse import (
    PartialResult,
    ProposedEditResponse,
    RecourseAcceptRequest,
    RecourseAcceptResponse,
    RecourseGenerateRequest,
    RecourseGenerateResponse,
)
from backend.app.services import (
    baseline_service,
    experiment_logger,
    export_service,
    recourse_engine,
)
from backend.app.services import explanation_service as explanation_svc
from backend.app.services import optimizer as optimizer_svc
from backend.app.services import verifier as verifier_svc

router = APIRouter(tags=["recourse"])


@router.post("/recourse/generate")
async def generate_recourse(
    body: RecourseGenerateRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Generate and optimize counterfactual recourse edits.

    1. Resolves ResumeVersion and JobDescription with resilient fallbacks
    2. Calls the recourse engine to produce ProposedEdit candidates
    3. Calls the optimizer to select the minimal-cost feasible subset
    4. Returns either a feasible recourse set or an infeasible response
       with partial_result and constraints_violated.
    """
    # ── Resolve ResumeVersion ─────────────────────────────────────────────
    resume_version = db.get(ResumeVersion, body.resume_version_id)
    if resume_version is None:
        # Also allow lookup by original_resume_id if a caller passed resume_id
        resume_version = db.execute(
            select(ResumeVersion).where(
                ResumeVersion.original_resume_id == body.resume_version_id
            ).order_by(ResumeVersion.version_number.desc())
        ).scalars().first()

    if resume_version is None:
        resume_doc = db.get(ResumeDocument, body.resume_version_id)
        if resume_doc is not None:
            resume_version = ResumeVersion(
                id=uuid.uuid4(),
                original_resume_id=resume_doc.id,
                version_number=1,
                content=resume_doc.extracted_text,
                ats_score=0.0,
                decision=ATSDecision.FAIL,
            )
            db.add(resume_version)
            db.commit()

    if resume_version is None:
        return error_response(
            "NOT_FOUND",
            "Resume version not found. Please click 'New Session' and submit your resume again.",
            status_code=404,
        )

    actual_rv_id = resume_version.id

    # ── Resolve JobDescription ────────────────────────────────────────────
    jd = db.get(JobDescription, body.job_description_id)
    if jd is None:
        return error_response(
            "NOT_FOUND",
            (
                "Job description not found. "
                "Please click 'New Session' and submit a job description."
            ),
            status_code=404,
        )
    actual_jd_id = jd.id

    # ── Generate edit candidates ──────────────────────────────────────────
    edits, status, infeasible_reason, infeasible_detail = recourse_engine.generate(
        db=db,
        resume_version_id=actual_rv_id,
        job_description_id=actual_jd_id,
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
        return success_response(response.model_dump(mode="json"), status_code=201)

    # ── Fetch supporting data for optimizer ───────────────────────────────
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
                JobRequirement.job_description_id == actual_jd_id
            )
        ).scalars().all()
    )

    jd_skills = list(
        dict.fromkeys(
            skill
            for req in jd_requirements
            for skill in req.normalized_skills
        )
    )

    # ── Run optimizer ─────────────────────────────────────────────────────
    config = body.optimization_config
    opt_result = optimizer_svc.optimize(
        db=db,
        edits=edits,
        resume_version=resume_version,
        usable_facts=usable_facts,
        jd_requirement_skills=jd_skills,
        config=config,
        jd_text=jd.raw_text,
    )

    recourse_id = uuid.uuid4()

    def _build_edit_response(e: ProposedEdit) -> ProposedEditResponse:
        card = explanation_svc.build_card(
            edit=e,
            facts=list(e.evidence_facts or []),
            requirements=list(e.job_requirements or []),
        )
        return ProposedEditResponse(
            id=e.id,
            edit_id=e.id,
            original_text=e.original_text,
            proposed_text=e.proposed_text,
            edit_type=card.edit_type,
            evidence_fact_ids=card.evidence_fact_ids,
            evidence_claim_texts=card.evidence_claim_texts,
            job_requirement_ids=card.job_requirement_ids,
            requirement_texts=card.requirement_texts,
            verification_status=card.verification_status,
            edit_cost=card.edit_cost,
            score_contribution=card.score_contribution,
            prose_description=card.prose_description,
            ats_improvement_reason=card.ats_improvement_reason,
            can_confirm=card.can_confirm,
            can_reject=card.can_reject,
        )

    base_score = float(resume_version.ats_score or 0.0)

    if opt_result.status == "infeasible":
        # Build partial result
        partial_edits = [
            _build_edit_response(e)
            for e in (opt_result.partial_result.edits if opt_result.partial_result else [])
        ]
        partial_score = (
            opt_result.partial_result.projected_score if opt_result.partial_result else base_score
        )
        partial = PartialResult(
            edits=partial_edits,
            total_edit_cost=(
                opt_result.partial_result.total_edit_cost if opt_result.partial_result else 0.0
            ),
            projected_score=partial_score,
        )
        delta = round(partial_score - base_score, 4)
        response = RecourseGenerateResponse(
            recourse_id=recourse_id,
            status="infeasible",
            baseline_score=base_score,
            score_delta=delta,
            summary=(
                f"Best grounded subset moves score from {base_score:.1%} to {partial_score:.1%} "
                f"({delta:+.1%}), short of the {config.threshold:.0%} threshold "
                "without adding unverified claims."
            ),
            reason="threshold",
            detail=(
                "No subset of edits could cross the ATS threshold"
                " while satisfying all constraints."
            ),
            constraints_violated=opt_result.constraints_violated,
            partial_result=partial,
        )
        return success_response(response.model_dump(mode="json"), status_code=201)

    # ── Build feasible response ───────────────────────────────────────────
    accepted_edit_responses = [
        _build_edit_response(e)
        for e in opt_result.accepted_edits
    ]
    delta = round(opt_result.projected_score - base_score, 4)

    response = RecourseGenerateResponse(
        recourse_id=recourse_id,
        status="feasible",
        baseline_score=base_score,
        score_delta=delta,
        summary=(
            f"Selected {len(accepted_edit_responses)} minimal grounded "
            f"{'edit' if len(accepted_edit_responses) == 1 else 'edits'} "
            f"(total cost {opt_result.total_edit_cost:.3f}), raising ATS score from "
            f"{base_score:.1%} to {opt_result.projected_score:.1%} ({delta:+.1%})."
        ),
        accepted_edits=accepted_edit_responses,
        total_edit_cost=opt_result.total_edit_cost,
        projected_score=opt_result.projected_score,
        projected_decision=opt_result.projected_decision,  # type: ignore[arg-type]
    )
    return success_response(response.model_dump(mode="json"), status_code=201)


# ── POST /api/recourse/{resume_version_id}/verify ─────────────────────────────

@router.post("/recourse/{resume_version_id}/verify")
async def verify_recourse(
    resume_version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> JSONResponse:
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
    except ResourceNotFoundError as exc:
        return error_response("NOT_FOUND", exc.message, status_code=404)

    report_responses = [
        VerificationReportResponse(
            edit_id=r.edit_id,
            methods_used=list(r.methods_used),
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
    return success_response(response.model_dump(mode="json"))


# ── PATCH /api/recourse/edits/{edit_id}/status ────────────────────────────────

@router.patch("/recourse/edits/{edit_id}/status")
async def update_edit_status(
    edit_id: uuid.UUID,
    body: EditStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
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
    except ResourceNotFoundError as exc:
        return error_response("NOT_FOUND", exc.message, status_code=404)
    except ValueError as exc:
        return error_response("INVALID_REQUEST", str(exc), status_code=422)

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
    return success_response(response.model_dump(mode="json"))


# ── POST /api/recourse/{resume_version_id}/accept ─────────────────────────────


@router.post("/recourse/{resume_version_id}/accept")
async def accept_recourse(
    resume_version_id: uuid.UUID,
    body: RecourseAcceptRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Apply accepted ProposedEdits to create a new ResumeVersion and log an ExperimentRun.

    Requirements: 9.1–9.6, 10.1
    """
    base_version = db.get(ResumeVersion, resume_version_id)
    if base_version is None:
        return error_response(
            "NOT_FOUND",
            f"ResumeVersion '{resume_version_id}' not found.",
            status_code=404,
        )

    all_rv_edits = list(
        db.execute(
            select(ProposedEdit).where(
                ProposedEdit.resume_version_id == resume_version_id
            )
        )
        .scalars()
        .all()
    )

    if body.edit_ids:
        edit_id_set = set(body.edit_ids)
        accepted_edits = [e for e in all_rv_edits if e.id in edit_id_set]
    else:
        accepted_edits = [
            e
            for e in all_rv_edits
            if (
                e.verification_status.value
                if hasattr(e.verification_status, "value")
                else str(e.verification_status)
            )
            != VerificationStatus.UNSUPPORTED.value
        ]

    jd: JobDescription | None = (
        db.get(JobDescription, body.job_description_id)
        if body.job_description_id is not None
        else None
    )

    new_version = export_service.apply_edits(
        db=db,
        base_version=base_version,
        accepted_edits=accepted_edits,
        jd_text=jd.raw_text if jd is not None else None,
        threshold=body.threshold,
        skill_overlap_weight=body.skill_overlap_weight,
        sbert_weight=body.sbert_weight,
    )

    original_score = float(base_version.ats_score or 0.0)
    final_score = float(
        new_version.ats_score if new_version.ats_score is not None else original_score
    )
    score_delta = round(final_score - original_score, 4)

    experiment_run_id: uuid.UUID | None = None
    if body.log_experiment and jd is not None:
        decision_flipped = (
            final_score >= body.threshold and original_score < body.threshold
        )
        total_edit_cost = sum(float(e.edit_cost or 0.0) for e in accepted_edits)

        n_all = len(all_rv_edits)
        grounded = sum(
            1
            for e in all_rv_edits
            if (
                e.verification_status.value
                if hasattr(e.verification_status, "value")
                else str(e.verification_status)
            )
            in (
                VerificationStatus.SUPPORTED.value,
                VerificationStatus.PARTIALLY_SUPPORTED.value,
            )
        )
        unsupported = sum(
            1
            for e in all_rv_edits
            if (
                e.verification_status.value
                if hasattr(e.verification_status, "value")
                else str(e.verification_status)
            )
            == VerificationStatus.UNSUPPORTED.value
        )

        # Fact preservation across candidate facts
        facts = list(
            db.execute(
                select(CandidateFact).where(
                    CandidateFact.candidate_id == base_version.original_resume.candidate_id
                )
            )
            .scalars()
            .all()
        )
        rev_lower = new_version.content.lower()
        preserved = sum(
            1
            for f in facts
            if f.claim_text
            and any(t in rev_lower for t in f.claim_text.lower().split() if len(t) > 2)
        )

        exp_payload = ExperimentRunCreate(
            resume_id=base_version.original_resume_id,
            job_description_id=jd.id,
            model_configuration={
                "sbert_model": "all-MiniLM-L6-v2",
                "spacy_model": "en_core_web_sm",
                "ats_skill_weight": body.skill_overlap_weight,
                "ats_sbert_weight": body.sbert_weight,
                "threshold": body.threshold,
            },
            baseline_method="proposed",
            original_score=original_score,
            final_score=final_score,
            threshold=body.threshold,
            decision_flipped=decision_flipped,
            total_edit_cost=total_edit_cost,
            grounding_metrics=GroundingMetrics(
                evidence_grounding_rate=(grounded / n_all if n_all > 0 else 0.0),
                unsupported_claim_rate=(unsupported / n_all if n_all > 0 else 0.0),
                original_fact_preservation_rate=(
                    preserved / len(facts) if facts else 1.0
                ),
            ),
            edit_ids=[e.id for e in all_rv_edits],
        )
        run = experiment_logger.create_run(db=db, payload=exp_payload)
        experiment_run_id = run.id
        baseline_service.ensure_baselines_for_pair(
            db=db,
            resume_id=base_version.original_resume_id,
            job_description_id=jd.id,
            threshold=body.threshold,
            skill_weight=body.skill_overlap_weight,
            sbert_weight=body.sbert_weight,
        )

    dec_str: str | None
    if new_version.decision is None:
        dec_str = None
    elif hasattr(new_version.decision, "value"):
        dec_str = str(new_version.decision.value)
    else:
        dec_str = str(new_version.decision)
    resp = RecourseAcceptResponse(
        resume_version_id=new_version.id,
        original_resume_id=new_version.original_resume_id,
        version_number=new_version.version_number,
        content=new_version.content,
        ats_score=new_version.ats_score,
        decision=dec_str,
        score_delta=score_delta,
        summary=(
            f"Applied {len(accepted_edits)} verified "
            f"{'edit' if len(accepted_edits) == 1 else 'edits'} "
            f"to create Resume v{new_version.version_number} "
            f"({original_score:.1%} → {final_score:.1%}, {score_delta:+.1%})."
        ),
        experiment_run_id=experiment_run_id,
    )
    return success_response(resp.model_dump(mode="json"), status_code=201)
