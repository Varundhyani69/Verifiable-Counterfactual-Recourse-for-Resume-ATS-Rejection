"""
ExperimentRun ORM model and its junction table.

ExperimentRun is append-only (Req 10.8, Property 24).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Boolean, Column, Float, ForeignKey, Integer, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base
from backend.app.models.enums import BaselineMethod
from backend.app.models.mixins import GUID, AppendOnlyMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.app.models.proposed_edit import ProposedEdit


# ── Junction: ExperimentRun ↔ ProposedEdit (all edits, not just accepted) ─────
experiment_run_edits = Table(
    "experiment_run_edits",
    Base.metadata,
    Column(
        "experiment_run_id",
        GUID(),
        ForeignKey("experiment_runs.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "proposed_edit_id",
        GUID(),
        ForeignKey("proposed_edits.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ExperimentRun(AppendOnlyMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    Append-only log of a single recourse evaluation session.
    """

    __tablename__ = "experiment_runs"

    resume_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("resume_documents.id"),
        nullable=False,
        doc="FK → resume_documents(id) (Req 14.5)",
    )
    job_description_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("job_descriptions.id"),
        nullable=False,
        doc="FK → job_descriptions(id) (Req 14.5)",
    )
    model_configuration: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        doc=(
            "Keys: sbert_model, sbert_version, spacy_model, spacy_version, "
            "ats_skill_weight, ats_sbert_weight, threshold, edit_cost_weights"
        ),
    )
    baseline_method: Mapped[BaselineMethod] = mapped_column(
        String(20),
        nullable=False,
        doc="One of: original_resume, generic_llm, proposed",
    )
    original_score: Mapped[float] = mapped_column(Float, nullable=False)
    final_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Partial result score for infeasible runs",
    )
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    decision_flipped: Mapped[bool] = mapped_column(Boolean, nullable=False)
    total_edit_cost: Mapped[float] = mapped_column(Float, nullable=False)
    grounding_metrics: Mapped[dict[str, float]] = mapped_column(
        JSON,
        nullable=False,
        doc=(
            "Keys: evidence_grounding_rate, unsupported_claim_rate, "
            "original_fact_preservation_rate — all in [0.0, 1.0]"
        ),
    )
    random_seed: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="NULL if no stochastic component was used",
    )
    token_usage: Mapped[dict[str, int] | None] = mapped_column(
        JSON,
        nullable=True,
        doc="Optional LLM token counts (prompt_tokens, completion_tokens, total_tokens)",
    )
    estimated_cost_usd: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Estimated USD cost when model pricing is available",
    )
    duration_ms: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Execution duration in milliseconds",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="completed",
        server_default="completed",
        doc="Run status: completed | partial | failed",
    )

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("status", "completed")
        super().__init__(**kwargs)

    # Relationships
    all_edits: Mapped[list[ProposedEdit]] = relationship(
        "ProposedEdit",
        secondary=experiment_run_edits,
        doc="ALL generated edits including rejected ones (Req 10.4)",
    )

    def __repr__(self) -> str:
        return (
            f"<ExperimentRun id={self.id} method={self.baseline_method} "
            f"flipped={self.decision_flipped} score={self.original_score:.3f}"
            f"→{self.final_score:.3f}>"
        )
