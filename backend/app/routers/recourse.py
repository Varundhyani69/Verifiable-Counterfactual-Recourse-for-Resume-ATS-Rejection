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
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.exceptions import (
    ResourceNotFoundError,
    ScoringError,
)
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import ATSDecision, VerificationStatus
from backend.app.models.job_description import JobDescription
from backend.app.models.job_requirement import JobRequirement
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.recourse_run import RecourseRun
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
    OptimizationConfig,
    PartialResult,
    ProposedEditResponse,
    RecourseAcceptRequest,
    RecourseAcceptResponse,
    RecourseGenerateRequest,
    RecourseGenerateResponse,
    WordingRefineRequest,
)
from backend.app.services import (
    baseline_service,
    experiment_logger,
    export_service,
    llm_service,
    recourse_engine,
)
from backend.app.services import explanation_service as explanation_svc
from backend.app.services import optimizer as optimizer_svc
from backend.app.services import verifier as verifier_svc
from backend.app.services.llm_service import (
    LLMConfigurationError,
    LLMServiceError,
)

router = APIRouter(tags=["recourse"])


@router.get("/llm/status")
async def get_llm_status() -> JSONResponse:
    """Return non-sensitive runtime status for optional OpenAI integration."""
    status = llm_service.resolve_llm_status()
    enabled = bool(status.get("llm_enabled", False))
    ready = bool(status.get("ready", False))
    api_present = bool(status.get("api_key_present", False))
    config_err = (
        "OPENAI_API_KEY (or legacy LLM_API_KEY) is not set while LLM_ENABLED=true."
        if enabled and not api_present
        else None
    )
    return success_response(
        {
            "enabled": enabled,
            "provider": status.get("provider", "local"),
            "model": status.get("model"),
            "available": ready,
            "configuration_error": config_err,
            "disclosure": (
                status.get("disclosure")
                if enabled
                else (
                    "Local AI Mode active: all scoring, verification, optimization, "
                    "and exports run locally without external APIs."
                )
            ),
        }
    )


def _edit_to_response(e: ProposedEdit, *, base_score: float | None = None) -> ProposedEditResponse:
    """Serialize a ProposedEdit alongside its ExplanationCard fields."""
    card = explanation_svc.build_card(
        edit=e,
        facts=list(e.evidence_facts or []),
        requirements=list(e.job_requirements or []),
        ats_score_before=base_score,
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

    # ── Persist isolated RecourseRun ──────────────────────────────────────
    config = body.optimization_config
    run = RecourseRun(
        id=uuid.uuid4(),
        resume_version_id=actual_rv_id,
        original_resume_id=resume_version.original_resume_id,
        job_description_id=actual_jd_id,
        ats_config={
            "skill_overlap_weight": config.skill_overlap_weight,
            "sbert_weight": config.sbert_weight,
            "threshold": config.threshold,
            "sbert_model_name": "all-MiniLM-L6-v2",
        },
        optimization_config=config.model_dump(mode="json"),
        status="running",
    )
    db.add(run)
    db.flush()

    # ── Generate edit candidates ──────────────────────────────────────────
    edits, status, infeasible_reason, infeasible_detail = recourse_engine.generate(
        db=db,
        resume_version_id=actual_rv_id,
        job_description_id=actual_jd_id,
    )
    for edit in edits:
        edit.recourse_run_id = run.id

    if status == "infeasible":
        run.status = "infeasible"
        run.completed_at = datetime.now(UTC)
        db.commit()
        response = RecourseGenerateResponse(
            recourse_id=run.id,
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
    try:
        opt_result = optimizer_svc.optimize(
            db=db,
            edits=edits,
            resume_version=resume_version,
            usable_facts=usable_facts,
            jd_requirement_skills=jd_skills,
            config=config,
            jd_text=jd.raw_text,
        )
    except (ScoringError, RuntimeError) as exc:
        db.rollback()
        return error_response(
            "SBERT_FAILURE",
            f"Optimization ATS scoring failed: {exc}",
            status_code=502,
        )

    run.status = opt_result.status
    run.completed_at = datetime.now(UTC)
    db.commit()

    base_score = float(resume_version.ats_score or 0.0)

    if opt_result.status == "infeasible":
        partial_edits = [
            _edit_to_response(e, base_score=base_score)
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
            recourse_id=run.id,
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
            search_evaluations=opt_result.search_evaluations,
            search_budget=opt_result.search_budget,
            is_globally_optimal=opt_result.is_globally_optimal,
            scoring_mode=opt_result.scoring_mode,
        )
        return success_response(response.model_dump(mode="json"), status_code=201)

    # ── Build feasible response ───────────────────────────────────────────
    accepted_edit_responses = [
        _edit_to_response(e, base_score=base_score)
        for e in opt_result.accepted_edits
    ]
    delta = round(opt_result.projected_score - base_score, 4)

    response = RecourseGenerateResponse(
        recourse_id=run.id,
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
        search_evaluations=opt_result.search_evaluations,
        search_budget=opt_result.search_budget,
        is_globally_optimal=opt_result.is_globally_optimal,
        scoring_mode=opt_result.scoring_mode,
    )
    return success_response(response.model_dump(mode="json"), status_code=201)


# ── POST /api/recourse/{resume_version_id}/verify ─────────────────────────────

@router.post("/recourse/{resume_version_id}/verify")
async def verify_recourse(
    resume_version_id: uuid.UUID,
    recourse_run_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Verify ProposedEdits for a given ResumeVersion (and optional RecourseRun).

    Runs the 4-step verification pipeline, excludes newly flagged Unsupported
    edits, re-optimizes remaining verified edits when a matching RecourseRun
    is present, and returns full verification diagnostics.
    """
    llm_status = llm_service.resolve_llm_status()
    llm_cfg = (
        verifier_svc.LLMConfig(enabled=True)
        if llm_status.get("ready")
        else None
    )

    try:
        reports = verifier_svc.verify_batch(
            db=db,
            resume_version_id=resume_version_id,
            llm_config=llm_cfg,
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
            new_entities=list(getattr(r, "new_entities", []) or []),
            source_grounding=str(getattr(r, "source_grounding", "unchecked")),
            model_available=bool(getattr(r, "model_available", True)),
            model_error=getattr(r, "model_error", None),
            advisory_notes=list(getattr(r, "advisory_notes", []) or []),
        )
        for r in reports
    ]

    # Locate matching RecourseRun and re-optimize excluding newly Unsupported edits
    run: RecourseRun | None = (
        db.get(RecourseRun, recourse_run_id)
        if recourse_run_id is not None
        else db.execute(
            select(RecourseRun)
            .where(RecourseRun.resume_version_id == resume_version_id)
            .order_by(RecourseRun.created_at.desc())
        )
        .scalars()
        .first()
    )
    if run is not None:
        run.verification_reports = [rr.model_dump(mode="json") for rr in report_responses]

    unsupported_ids = {
        r.edit_id
        for r in report_responses
        if r.assigned_status == VerificationStatus.UNSUPPORTED.value
    }
    reoptimized_edit_ids: list[uuid.UUID] | None = None
    reoptimization_status: str | None = None
    reoptimization_detail: str | None = None

    if unsupported_ids and run is not None:
        rv = db.get(ResumeVersion, resume_version_id)
        jd = db.get(JobDescription, run.job_description_id)
        if rv is not None and jd is not None:
            candidate_edits = list(
                db.execute(
                    select(ProposedEdit).where(
                        ProposedEdit.resume_version_id == resume_version_id,
                        ProposedEdit.verification_status != VerificationStatus.UNSUPPORTED,
                    )
                )
                .scalars()
                .all()
            )
            # Deduplicate identical proposals across prior retries
            seen_keys: set[tuple[str, str, str]] = set()
            dedup_edits: list[ProposedEdit] = []
            for e in candidate_edits:
                key = (
                    e.original_text.strip(),
                    e.proposed_text.strip(),
                    e.edit_type.value if hasattr(e.edit_type, "value") else str(e.edit_type),
                )
                if key not in seen_keys:
                    seen_keys.add(key)
                    dedup_edits.append(e)

            if not dedup_edits:
                reoptimized_edit_ids = []
                reoptimization_status = "no_remaining_edits"
                reoptimization_detail = (
                    "All candidate edits were flagged Unsupported; "
                    "no verified edits remain for re-optimization."
                )
            else:
                usable_facts = list(
                    db.execute(
                        select(CandidateFact).where(
                            CandidateFact.candidate_id == rv.original_resume.candidate_id,
                            CandidateFact.verification_status != VerificationStatus.UNSUPPORTED,
                        )
                    )
                    .scalars()
                    .all()
                )
                jd_reqs = list(
                    db.execute(
                        select(JobRequirement).where(JobRequirement.job_description_id == jd.id)
                    )
                    .scalars()
                    .all()
                )
                jd_skills = list(
                    dict.fromkeys(s for req in jd_reqs for s in req.normalized_skills)
                )
                try:
                    opt_cfg = OptimizationConfig(**(run.optimization_config or {}))
                    reopt = optimizer_svc.optimize(
                        db=db,
                        edits=dedup_edits,
                        resume_version=rv,
                        usable_facts=usable_facts,
                        jd_requirement_skills=jd_skills,
                        config=opt_cfg,
                        jd_text=jd.raw_text,
                    )
                    if reopt.status == "feasible":
                        reoptimized_edit_ids = [e.id for e in reopt.accepted_edits]
                        reoptimization_status = "feasible"
                        reoptimization_detail = (
                            f"Re-optimized {len(reoptimized_edit_ids)} eligible edit(s) "
                            "excluding Unsupported proposals."
                        )
                    else:
                        partial_edits_list = (
                            reopt.partial_result.edits if reopt.partial_result else []
                        )
                        reoptimized_edit_ids = [e.id for e in partial_edits_list]
                        reoptimization_status = "infeasible"
                        reoptimization_detail = (
                            "Excluded Unsupported edits; remaining edits form a "
                            "partial grounded set."
                        )
                except Exception as exc:
                    reoptimization_status = "unavailable"
                    reoptimization_detail = f"Automatic re-optimization unavailable: {exc}"
        elif unsupported_ids:
            reoptimization_status = "unavailable"
            reoptimization_detail = (
                "No matching RecourseRun context found for automatic re-optimization."
            )

    db.commit()

    response = VerifyResponse(
        resume_version_id=resume_version_id,
        verification_reports=report_responses,
        reoptimized_edit_ids=reoptimized_edit_ids,
        reoptimization_status=reoptimization_status,
        reoptimization_detail=reoptimization_detail,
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


@router.post("/recourse/refine-wording")
async def refine_wording_endpoint(
    body: WordingRefineRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Optional OpenAI-assisted truth-constrained resume wording refinement.

    Requires LLM_ENABLED=true and explicit user disclosure opt-in, then verifies
    that the returned text introduces no unsupported entities.
    """
    if not body.allow_external_transmission:
        return error_response(
            "EXTERNAL_PROCESSING_DISABLED",
            "External OpenAI transmission was declined by the user.",
            status_code=400,
        )

    rv = db.get(ResumeVersion, body.resume_version_id)
    if rv is None:
        return error_response(
            "NOT_FOUND",
            f"ResumeVersion '{body.resume_version_id}' not found.",
            status_code=404,
        )
    jd = db.get(JobDescription, body.job_description_id)
    if jd is None:
        return error_response(
            "NOT_FOUND",
            f"JobDescription '{body.job_description_id}' not found.",
            status_code=404,
        )

    facts = list(
        db.execute(
            select(CandidateFact).where(
                CandidateFact.candidate_id == rv.original_resume.candidate_id,
                CandidateFact.verification_status != VerificationStatus.UNSUPPORTED,
            )
        )
        .scalars()
        .all()
    )
    jd_reqs = list(
        db.execute(select(JobRequirement).where(JobRequirement.job_description_id == jd.id))
        .scalars()
        .all()
    )

    allowed_facts = {str(f.id): f.claim_text for f in facts}
    try:
        refined_out, meta = llm_service.refine_resume_wording(
            original_statement=body.selected_text or rv.content,
            allowed_facts=allowed_facts,
            jd_requirements=[r.requirement_text for r in jd_reqs],
        )
    except LLMConfigurationError as exc:
        return error_response("LLM_CONFIGURATION_ERROR", str(exc), status_code=exc.http_status)
    except LLMServiceError as exc:
        return error_response(exc.code, str(exc), status_code=exc.http_status)

    # Re-run deterministic entity safety guard on the LLM output
    introduced_entities = verifier_svc.check_introduced_entities(refined_out.refined_text, facts)
    entity_safe = len(introduced_entities) == 0

    return success_response(
        {
            "refined_text": refined_out.refined_text,
            "rationale": refined_out.changes_made,
            "grounded_fact_ids": list(refined_out.cited_fact_ids),
            "entity_safe": entity_safe,
            "introduced_entities": introduced_entities,
            "token_usage": {
                "prompt_tokens": meta.prompt_tokens,
                "completion_tokens": meta.completion_tokens,
                "total_tokens": meta.total_tokens,
            },
            "estimated_cost_usd": meta.estimated_cost_usd,
        }
    )


@router.post("/recourse/{resume_version_id}/accept")
async def accept_recourse(
    resume_version_id: uuid.UUID,
    body: RecourseAcceptRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Enforce strict verification policy, apply accepted edits atomically to a
    new immutable ResumeVersion, recalculate ATS score, and log ExperimentRun.
    """
    base_version = db.get(ResumeVersion, resume_version_id)
    if base_version is None:
        return error_response(
            "NOT_FOUND",
            f"ResumeVersion '{resume_version_id}' not found.",
            status_code=404,
        )

    if not body.edit_ids:
        return error_response(
            "INVALID_REQUEST",
            "Explicit edit_ids are required; empty acceptance requests are not permitted.",
            status_code=422,
        )

    if len(set(body.edit_ids)) != len(body.edit_ids):
        return error_response(
            "INVALID_REQUEST",
            "Duplicate edit IDs are not permitted in an acceptance request.",
            status_code=422,
        )

    if body.recourse_run_id is not None:
        run = db.get(RecourseRun, body.recourse_run_id)
        if run is None or run.resume_version_id != resume_version_id:
            return error_response(
                "NOT_FOUND",
                (
                    f"RecourseRun '{body.recourse_run_id}' does not belong to "
                    f"ResumeVersion '{resume_version_id}'."
                ),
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
    edits_by_id = {e.id: e for e in all_rv_edits}

    accepted_edits: list[ProposedEdit] = []
    for eid in body.edit_ids:
        edit = edits_by_id.get(eid)
        if edit is None:
            exists_elsewhere = db.get(ProposedEdit, eid)
            if exists_elsewhere is not None:
                return error_response(
                    "INVALID_REQUEST",
                    (
                        f"ProposedEdit '{eid}' belongs to a different ResumeVersion "
                        "and cannot be accepted here."
                    ),
                    status_code=422,
                )
            return error_response(
                "NOT_FOUND",
                f"ProposedEdit '{eid}' not found.",
                status_code=404,
            )

        if body.recourse_run_id is not None and edit.recourse_run_id != body.recourse_run_id:
            return error_response(
                "INVALID_REQUEST",
                f"ProposedEdit '{eid}' belongs to a different recourse run.",
                status_code=422,
            )

        status_val = (
            edit.verification_status.value
            if hasattr(edit.verification_status, "value")
            else str(edit.verification_status)
        )
        if status_val == VerificationStatus.UNSUPPORTED.value:
            return error_response(
                "UNSUPPORTED_EDIT",
                f"Edit '{eid}' is Unsupported and cannot be accepted into the final resume.",
                status_code=422,
            )
        if status_val == VerificationStatus.NEEDS_CONFIRMATION.value:
            return error_response(
                "UNRESOLVED_EDIT",
                f"Edit '{eid}' requires confirmation or rejection before acceptance.",
                status_code=422,
            )
        if (
            status_val == VerificationStatus.PARTIALLY_SUPPORTED.value
            and not body.allow_partially_supported
        ):
            return error_response(
                "PARTIALLY_SUPPORTED_EDIT",
                (
                    f"Edit '{eid}' is Partially Supported and requires explicit review override "
                    "(allow_partially_supported=true) before acceptance."
                ),
                status_code=422,
            )

        accepted_edits.append(edit)

    jd: JobDescription | None = (
        db.get(JobDescription, body.job_description_id)
        if body.job_description_id is not None
        else None
    )

    _, applied_ids, skipped_edits = export_service.render_revised_text_with_report(
        base_version.content, accepted_edits
    )

    try:
        new_version = export_service.apply_edits(
            db=db,
            base_version=base_version,
            accepted_edits=accepted_edits,
            jd_text=jd.raw_text if jd is not None else None,
            threshold=body.threshold,
            skill_overlap_weight=body.skill_overlap_weight,
            sbert_weight=body.sbert_weight,
        )
    except (ScoringError, RuntimeError) as exc:
        db.rollback()
        return error_response(
            "SBERT_FAILURE",
            f"Final ATS scoring failed during acceptance; no new version was created: {exc}",
            status_code=502,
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
        exp_run = experiment_logger.create_run(db=db, payload=exp_payload)
        experiment_run_id = uuid.UUID(str(exp_run.id))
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
            f"Applied {len(applied_ids)} verified "
            f"{'edit' if len(applied_ids) == 1 else 'edits'} "
            f"to create Resume v{new_version.version_number} "
            f"({original_score:.1%} → {final_score:.1%}, {score_delta:+.1%})."
        ),
        experiment_run_id=experiment_run_id,
        applied_edit_ids=applied_ids,
        skipped_edits=skipped_edits,
        scoring_mode="hybrid_ats" if jd is not None else "baseline_preserved",
    )
    return success_response(resp.model_dump(mode="json"), status_code=201)
