"""
Baseline evaluation service for comparative research experiments.

Produces real, inspectable ExperimentRun records for comparative baselines
used alongside the truth-constrained ``proposed`` approach:
  - ``original_resume``    — unmodified baseline resume (0 edits, cost 0.0, no flip)
  - ``heuristic_baseline`` — deterministic keyless rule-based unconstrained
                             rewrite baseline that inserts missing JD skills
                             without evidence grounding
  - ``generic_llm``        — genuine OpenAI-driven unconstrained rewrite baseline
                             (only runs when LLM_ENABLED=true and configured;
                             never falls back to heuristic rules under LLM name)

Requirements: 10.1–10.8
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.exceptions import ResourceNotFoundError
from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import ATSDecision, EditType, VerificationStatus
from backend.app.models.experiment_run import ExperimentRun
from backend.app.models.job_description import JobDescription
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_document import ResumeDocument
from backend.app.models.resume_version import ResumeVersion
from backend.app.schemas.experiment import ExperimentRunCreate, GroundingMetrics
from backend.app.schemas.recourse import OptimizationConfig
from backend.app.services import experiment_logger, llm_service, optimizer
from backend.app.services.ats_scorer import ScoringConfig
from backend.app.services.ats_scorer import score as ats_score

_logger = logging.getLogger(__name__)


def _fact_preservation_rate(facts: list[CandidateFact], revised_text: str) -> float:
    """Fraction of candidate facts still represented in ``revised_text``."""
    fact_texts = [f.claim_text for f in facts if f.claim_text]
    if not fact_texts:
        return 1.0
    rev_lower = revised_text.lower()
    preserved = sum(
        1
        for ft in fact_texts
        if any(tok in rev_lower for tok in ft.lower().split() if len(tok) > 2)
    )
    return preserved / len(fact_texts)


def _missing_jd_skills(
    resume_text: str,
    facts: list[CandidateFact],
    jd: JobDescription,
) -> tuple[list[str], list[str]]:
    """Return ``(missing_from_resume, ungrounded_skills)`` for the JD."""
    resume_lower = resume_text.lower()
    usable_fact_text = " ".join(
        f.claim_text.lower()
        for f in facts
        if f.verification_status != VerificationStatus.UNSUPPORTED and f.claim_text
    )

    all_skills = list(
        dict.fromkeys(
            skill
            for req in jd.requirements
            for skill in (req.normalized_skills or [])
            if isinstance(skill, str) and skill.strip()
        )
    )
    missing = [s for s in all_skills if s.lower() not in resume_lower]
    ungrounded = [s for s in missing if s.lower() not in usable_fact_text]
    return missing, ungrounded


def _build_heuristic_baseline_edits(
    *,
    db: Session,
    resume: ResumeDocument,
    jd: JobDescription,
    facts: list[CandidateFact],
    base_version_id: uuid.UUID,
    opt_cfg: OptimizationConfig,
) -> tuple[list[ProposedEdit], str]:
    """Synthesize deterministic keyless heuristic baseline edits and revised text."""
    missing_skills, ungrounded_skills = _missing_jd_skills(
        resume.extracted_text, facts, jd
    )
    ungrounded_set = {s.lower() for s in ungrounded_skills}

    raw_specs: list[tuple[str, str, VerificationStatus]] = []
    if missing_skills:
        skill_slice = missing_skills[:8]
        has_ungrounded = any(s.lower() in ungrounded_set for s in skill_slice)
        raw_specs.append(
            (
                "Skills",
                f"Skills: {', '.join(skill_slice)}",
                VerificationStatus.UNSUPPORTED
                if has_ungrounded
                else VerificationStatus.PARTIALLY_SUPPORTED,
            )
        )
        for req in jd.requirements[:3]:
            req_skills = [s for s in (req.normalized_skills or []) if s in skill_slice]
            if req_skills:
                raw_specs.append(
                    (
                        "",
                        (
                            "Delivered scalable production systems utilizing "
                            f"{', '.join(req_skills)}."
                        ),
                        VerificationStatus.UNSUPPORTED,
                    )
                )
    else:
        raw_specs.append(
            (
                "",
                f"Summary alignment: {jd.raw_text[:180].strip()}",
                VerificationStatus.UNSUPPORTED,
            )
        )

    revised_text = resume.extracted_text.strip()
    created_edits: list[ProposedEdit] = []
    for orig_txt, prop_txt, status in raw_specs:
        if orig_txt and orig_txt in revised_text:
            revised_text = revised_text.replace(orig_txt, prop_txt, 1)
        elif prop_txt not in revised_text:
            revised_text = f"{revised_text}\n{prop_txt}"

        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=base_version_id,
            original_text=orig_txt,
            proposed_text=prop_txt,
            edit_type=EditType.SURFACE_QUALIFICATION,
            verification_status=status,
            edit_cost=0.0,
            score_contribution=0.0,
        )
        edit.edit_cost = optimizer.compute_edit_cost(
            edit, resume.extracted_text, opt_cfg
        )
        db.add(edit)
        created_edits.append(edit)

    db.flush()
    return created_edits, revised_text


def _build_openai_llm_baseline(
    *,
    db: Session,
    resume: ResumeDocument,
    jd: JobDescription,
    facts: list[CandidateFact],
    base_version_id: uuid.UUID,
    opt_cfg: OptimizationConfig,
) -> tuple[list[ProposedEdit], str, llm_service.LLMMetadata, str]:
    """
    Execute genuine OpenAI-driven unconstrained rewrite baseline and classify
    introduced claims against extracted candidate evidence.
    """
    usable_fact_text = " ".join(
        f.claim_text.lower()
        for f in facts
        if f.verification_status != VerificationStatus.UNSUPPORTED and f.claim_text
    )
    out, usage = llm_service.generate_llm_baseline_rewrite(
        resume_text=resume.extracted_text,
        jd_text=jd.raw_text,
    )

    revised_text = out.revised_resume.strip() or resume.extracted_text.strip()
    created_edits: list[ProposedEdit] = []
    for raw_edit in out.edits:
        orig_txt = str(raw_edit.original_text or "")
        prop_txt = str(raw_edit.proposed_text or "")
        if not prop_txt:
            continue
        prop_tokens = [t for t in prop_txt.lower().split() if len(t) > 3]
        matched = sum(1 for t in prop_tokens if t in usable_fact_text)
        ratio = matched / max(len(prop_tokens), 1)
        if ratio >= 0.75 and usable_fact_text:
            status = VerificationStatus.SUPPORTED
        elif ratio >= 0.35 and usable_fact_text:
            status = VerificationStatus.PARTIALLY_SUPPORTED
        else:
            status = VerificationStatus.UNSUPPORTED

        try:
            edit_type_enum = EditType(raw_edit.edit_type)
        except ValueError:
            edit_type_enum = EditType.REPHRASE

        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=base_version_id,
            original_text=orig_txt,
            proposed_text=prop_txt,
            edit_type=edit_type_enum,
            verification_status=status,
            edit_cost=0.0,
            score_contribution=0.0,
        )
        edit.edit_cost = optimizer.compute_edit_cost(
            edit, resume.extracted_text, opt_cfg
        )
        db.add(edit)
        created_edits.append(edit)

    if not created_edits and revised_text != resume.extracted_text.strip():
        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=base_version_id,
            original_text=resume.extracted_text[:200],
            proposed_text=revised_text[:200],
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.UNSUPPORTED,
            edit_cost=0.0,
            score_contribution=0.0,
        )
        edit.edit_cost = optimizer.compute_edit_cost(
            edit, resume.extracted_text, opt_cfg
        )
        db.add(edit)
        created_edits.append(edit)

    db.flush()
    model_name = str(usage.model or llm_service.resolve_llm_status().get("model") or "openai")
    return created_edits, revised_text, usage, model_name


def run_baseline_experiment(
    *,
    db: Session,
    resume_id: uuid.UUID,
    job_description_id: uuid.UUID,
    baseline_method: Literal["original_resume", "heuristic_baseline", "generic_llm"],
    threshold: float = 0.5,
    skill_weight: float = 0.5,
    sbert_weight: float = 0.5,
    random_seed: int | None = 42,
) -> ExperimentRun:
    """Execute and persist one baseline ``ExperimentRun``."""
    t_start = time.perf_counter()
    resume = db.get(ResumeDocument, resume_id)
    if resume is None:
        raise ResourceNotFoundError("ResumeDocument", str(resume_id))

    jd = db.get(JobDescription, job_description_id)
    if jd is None:
        raise ResourceNotFoundError("JobDescription", str(job_description_id))

    facts = list(
        db.execute(
            select(CandidateFact).where(CandidateFact.candidate_id == resume.candidate_id)
        )
        .scalars()
        .all()
    )

    scoring_cfg = ScoringConfig(
        skill_overlap_weight=skill_weight,
        sbert_weight=sbert_weight,
        threshold=threshold,
    )
    orig_result = ats_score(
        resume_text=resume.extracted_text,
        jd_text=jd.raw_text,
        config=scoring_cfg,
    )
    original_score = float(orig_result.total_score)

    model_cfg: dict[str, Any] = {
        "sbert_model": scoring_cfg.sbert_model_name,
        "spacy_model": "en_core_web_sm",
        "ats_skill_weight": skill_weight,
        "ats_sbert_weight": sbert_weight,
        "threshold": threshold,
    }

    if baseline_method == "original_resume":
        duration_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        payload = ExperimentRunCreate(
            resume_id=resume.id,
            job_description_id=jd.id,
            model_configuration=model_cfg,
            baseline_method="original_resume",
            original_score=original_score,
            final_score=original_score,
            threshold=threshold,
            decision_flipped=False,
            total_edit_cost=0.0,
            grounding_metrics=GroundingMetrics(
                evidence_grounding_rate=1.0,
                unsupported_claim_rate=0.0,
                original_fact_preservation_rate=1.0,
            ),
            random_seed=random_seed,
            duration_ms=duration_ms,
            status="completed",
            edit_ids=[],
        )
        return experiment_logger.create_run(db=db, payload=payload)

    # ── heuristic_baseline or genuine generic_llm baseline ────────────────
    max_ver = db.execute(
        select(func.max(ResumeVersion.version_number)).where(
            ResumeVersion.original_resume_id == resume.id
        )
    ).scalar()
    baseline_version = ResumeVersion(
        id=uuid.uuid4(),
        original_resume_id=resume.id,
        version_number=(max_ver or 0) + 1,
        content=resume.extracted_text,
        ats_score=original_score,
        decision=(
            ATSDecision.PASS if original_score >= threshold else ATSDecision.FAIL
        ),
    )
    db.add(baseline_version)
    db.flush()

    opt_cfg = OptimizationConfig(
        threshold=threshold,
        skill_overlap_weight=skill_weight,
        sbert_weight=sbert_weight,
    )
    token_usage_dict: dict[str, int] | None = None
    estimated_cost_usd: float | None = None

    if baseline_method == "heuristic_baseline":
        created_edits, revised_text = _build_heuristic_baseline_edits(
            db=db,
            resume=resume,
            jd=jd,
            facts=facts,
            base_version_id=baseline_version.id,
            opt_cfg=opt_cfg,
        )
        model_cfg["baseline_engine"] = "deterministic_heuristic"
    else:
        created_edits, revised_text, usage, llm_model = _build_openai_llm_baseline(
            db=db,
            resume=resume,
            jd=jd,
            facts=facts,
            base_version_id=baseline_version.id,
            opt_cfg=opt_cfg,
        )
        model_cfg["llm_provider"] = "openai"
        model_cfg["llm_model"] = llm_model
        token_usage_dict = {
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
        }
        estimated_cost_usd = usage.estimated_cost_usd

    final_result = ats_score(
        resume_text=revised_text,
        jd_text=jd.raw_text,
        config=scoring_cfg,
    )
    final_score = float(final_result.total_score)
    baseline_version.content = revised_text
    baseline_version.ats_score = final_score
    baseline_version.decision = (
        ATSDecision.PASS if final_score >= threshold else ATSDecision.FAIL
    )

    total_edits = len(created_edits)
    grounded = sum(
        1
        for e in created_edits
        if e.verification_status
        in (VerificationStatus.SUPPORTED, VerificationStatus.PARTIALLY_SUPPORTED)
    )
    unsupported = sum(
        1
        for e in created_edits
        if e.verification_status == VerificationStatus.UNSUPPORTED
    )
    total_edit_cost = sum(float(e.edit_cost or 0.0) for e in created_edits)
    decision_flipped = final_score >= threshold and original_score < threshold
    duration_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

    payload = ExperimentRunCreate(
        resume_id=resume.id,
        job_description_id=jd.id,
        model_configuration=model_cfg,
        baseline_method=baseline_method,
        original_score=original_score,
        final_score=final_score,
        threshold=threshold,
        decision_flipped=decision_flipped,
        total_edit_cost=total_edit_cost,
        grounding_metrics=GroundingMetrics(
            evidence_grounding_rate=(grounded / total_edits if total_edits > 0 else 0.0),
            unsupported_claim_rate=(
                unsupported / total_edits if total_edits > 0 else 0.0
            ),
            original_fact_preservation_rate=_fact_preservation_rate(
                facts, revised_text
            ),
        ),
        random_seed=random_seed,
        token_usage=token_usage_dict,
        estimated_cost_usd=estimated_cost_usd,
        duration_ms=duration_ms,
        status="completed",
        edit_ids=[e.id for e in created_edits],
    )
    return experiment_logger.create_run(db=db, payload=payload)


def _baseline_config_signature(
    method: str,
    threshold: float,
    skill_weight: float,
    sbert_weight: float,
) -> tuple[str, float, float, float]:
    return (
        method,
        round(threshold, 4),
        round(skill_weight, 4),
        round(sbert_weight, 4),
    )


def ensure_baselines_for_pair(
    *,
    db: Session,
    resume_id: uuid.UUID,
    job_description_id: uuid.UUID,
    threshold: float = 0.5,
    skill_weight: float = 0.5,
    sbert_weight: float = 0.5,
    include_llm: bool = False,
) -> list[ExperimentRun]:
    """
    Create missing comparative baseline runs for a resume+JD pair and config.

    Always runs deterministic local baselines (``original_resume`` and
    ``heuristic_baseline``). Runs ``generic_llm`` when *include_llm* is True
    or OpenAI mode is enabled & configured — never mislabeling heuristic
    results under ``generic_llm``.
    """
    existing_runs = list(
        db.execute(
            select(ExperimentRun).where(
                ExperimentRun.resume_id == resume_id,
                ExperimentRun.job_description_id == job_description_id,
            )
        )
        .scalars()
        .all()
    )
    existing_sigs = {
        _baseline_config_signature(
            str(r.baseline_method),
            float(r.threshold),
            float((r.model_configuration or {}).get("ats_skill_weight", 0.5)),
            float((r.model_configuration or {}).get("ats_sbert_weight", 0.5)),
        )
        for r in existing_runs
    }

    created: list[ExperimentRun] = []
    methods: list[Literal["original_resume", "heuristic_baseline", "generic_llm"]] = [
        "original_resume",
        "heuristic_baseline",
    ]
    llm_ready = bool(llm_service.resolve_llm_status().get("ready", False))
    if include_llm or llm_ready:
        methods.append("generic_llm")

    for method in methods:
        sig = _baseline_config_signature(method, threshold, skill_weight, sbert_weight)
        if sig in existing_sigs:
            continue
        if method == "generic_llm" and not include_llm and not llm_ready:
            continue
        try:
            run = run_baseline_experiment(
                db=db,
                resume_id=resume_id,
                job_description_id=job_description_id,
                baseline_method=method,
                threshold=threshold,
                skill_weight=skill_weight,
                sbert_weight=sbert_weight,
            )
            created.append(run)
        except Exception as exc:
            if method == "generic_llm" and not include_llm:
                _logger.warning("Skipping optional generic_llm baseline: %s", exc)
                continue
            raise
    return created


def backfill_missing_baselines(
    *,
    db: Session,
    resume_id: uuid.UUID | None = None,
    job_description_id: uuid.UUID | None = None,
    threshold: float | None = None,
    include_llm: bool = False,
) -> list[ExperimentRun]:
    """
    Generate missing baseline comparison runs for a given pair or all existing pairs.
    """
    if resume_id is not None and job_description_id is not None:
        return ensure_baselines_for_pair(
            db=db,
            resume_id=resume_id,
            job_description_id=job_description_id,
            threshold=threshold if threshold is not None else 0.5,
            include_llm=include_llm,
        )

    runs = list(
        db.execute(
            select(ExperimentRun).order_by(ExperimentRun.created_at.desc())
        )
        .scalars()
        .all()
    )
    seen_pairs: dict[tuple[uuid.UUID, uuid.UUID], ExperimentRun] = {}
    for run in runs:
        key = (run.resume_id, run.job_description_id)
        if key not in seen_pairs:
            seen_pairs[key] = run

    created_all: list[ExperimentRun] = []
    for (r_id, jd_id), sample_run in seen_pairs.items():
        cfg = sample_run.model_configuration or {}
        skill_w = float(cfg.get("ats_skill_weight", 0.5))
        sbert_w = float(cfg.get("ats_sbert_weight", 1.0 - skill_w))
        resolved_thresh = (
            threshold if threshold is not None else float(sample_run.threshold)
        )
        created_all.extend(
            ensure_baselines_for_pair(
                db=db,
                resume_id=r_id,
                job_description_id=jd_id,
                threshold=resolved_thresh,
                skill_weight=skill_w,
                sbert_weight=sbert_w,
                include_llm=include_llm,
            )
        )
    return created_all
