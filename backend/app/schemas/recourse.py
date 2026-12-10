"""
Pydantic schemas for the recourse engine and optimizer.

Covers:
- RecourseGenerateRequest / ProposedEditResponse / RecourseResult — generate endpoint
- OptimizationConfig — optimizer configuration
- InfeasibleResult  — returned when no valid edit set can satisfy constraints

Requirements: 5.1–5.8, 6.1–6.7
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

# ── Optimizer configuration ───────────────────────────────────────────────────


class OptimizationConfig(BaseModel):
    """
    Four-weight edit cost configuration.

    All four weights must sum to 1.0 (±1e-9 tolerance).
    """

    levenshtein_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    changed_statements_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    semantic_change_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    moved_sections_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    skill_overlap_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    sbert_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    max_subset_size: int = Field(default=10, ge=1, le=20)
    max_sbert_evals: int = Field(default=64, ge=1, le=500)

    @model_validator(mode="after")
    def weights_must_sum_to_one(self) -> OptimizationConfig:
        total = (
            self.levenshtein_weight
            + self.changed_statements_weight
            + self.semantic_change_weight
            + self.moved_sections_weight
        )
        if abs(total - 1.0) > 1e-9:
            raise ValueError(
                f"Optimization weights must sum to 1.0; got {total:.6f}."
            )
        score_total = self.skill_overlap_weight + self.sbert_weight
        if abs(score_total - 1.0) > 1e-9:
            raise ValueError(
                f"skill_overlap_weight + sbert_weight must sum to 1.0; got {score_total:.6f}."
            )
        return self


# ── Request / Response schemas ────────────────────────────────────────────────


class RecourseGenerateRequest(BaseModel):
    """Request body for POST /api/recourse/generate."""

    resume_version_id: uuid.UUID
    job_description_id: uuid.UUID
    optimization_config: OptimizationConfig = Field(
        default_factory=lambda: OptimizationConfig(
            levenshtein_weight=0.25,
            changed_statements_weight=0.25,
            semantic_change_weight=0.25,
            moved_sections_weight=0.25,
            threshold=0.5,
        )
    )


class ProposedEditResponse(BaseModel):
    """JSON shape for a single ProposedEdit in the API response."""

    id: uuid.UUID
    edit_id: uuid.UUID | None = None
    original_text: str
    proposed_text: str
    edit_type: str
    evidence_fact_ids: list[uuid.UUID]
    evidence_claim_texts: list[str] = Field(default_factory=list)
    job_requirement_ids: list[uuid.UUID]
    requirement_texts: list[str] = Field(default_factory=list)
    verification_status: str
    edit_cost: float
    score_contribution: float
    prose_description: str | None = None
    ats_improvement_reason: str | None = None
    verification_rationale: str | None = None
    new_entities: list[str] = Field(default_factory=list)
    model_available: bool = True
    can_confirm: bool = False
    can_reject: bool = False

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class PartialResult(BaseModel):
    """Lowest-cost partial edit set returned when optimization is infeasible."""

    edits: list[ProposedEditResponse]
    total_edit_cost: float
    projected_score: float


class RecourseGenerateResponse(BaseModel):
    """
    Full response for POST /api/recourse/generate.

    status == "feasible"   → accepted_edits, total_edit_cost, projected_score,
                             projected_decision all populated
    status == "infeasible" → reason, detail, constraints_violated, partial_result
    """

    recourse_id: uuid.UUID
    status: Literal["feasible", "infeasible"]
    baseline_score: float | None = None
    score_delta: float | None = None
    summary: str | None = None

    # Feasible fields
    accepted_edits: list[ProposedEditResponse] | None = None
    total_edit_cost: float | None = None
    projected_score: float | None = None
    projected_decision: Literal["pass", "fail"] | None = None

    # Search diagnostics
    search_evaluations: int | None = None
    search_budget: int | None = None
    is_globally_optimal: bool | None = None
    scoring_mode: str | None = None

    # Infeasible fields
    reason: str | None = None
    detail: str | None = None
    constraints_violated: list[str] | None = None
    partial_result: PartialResult | None = None


class RecourseAcceptRequest(BaseModel):
    """Request body for POST /api/recourse/{resume_version_id}/accept."""

    edit_ids: list[uuid.UUID] = Field(default_factory=list)
    recourse_run_id: uuid.UUID | None = None
    allow_partially_supported: bool = False
    job_description_id: uuid.UUID | None = None
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    skill_overlap_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    sbert_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    log_experiment: bool = True

    @model_validator(mode="after")
    def weights_must_sum_to_one(self) -> RecourseAcceptRequest:
        total = self.skill_overlap_weight + self.sbert_weight
        if abs(total - 1.0) > 1e-9:
            raise ValueError(
                f"skill_overlap_weight + sbert_weight must equal 1.0; got {total:.9f}."
            )
        return self


class RecourseAcceptResponse(BaseModel):
    """Response body for POST /api/recourse/{resume_version_id}/accept."""

    resume_version_id: uuid.UUID
    original_resume_id: uuid.UUID
    version_number: int
    content: str
    ats_score: float | None = None
    decision: str | None = None
    score_delta: float | None = None
    summary: str | None = None
    experiment_run_id: uuid.UUID | None = None
    applied_edit_ids: list[uuid.UUID] = Field(default_factory=list)
    skipped_edits: list[dict[str, str]] = Field(default_factory=list)
    scoring_mode: str | None = None


class WordingRefineRequest(BaseModel):
    """Request body for optional OpenAI-assisted wording refinement."""

    resume_version_id: uuid.UUID
    job_description_id: uuid.UUID
    selected_text: str | None = None
    allow_external_transmission: bool = True


# ── Internal data-transfer objects ───────────────────────────────────────────


class EditCandidate(BaseModel):
    """Intermediate DTO used inside the recourse engine before DB persistence."""

    original_text: str
    proposed_text: str
    edit_type: str
    evidence_fact_ids: list[uuid.UUID]
    job_requirement_ids: list[uuid.UUID]
    score_contribution: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)
