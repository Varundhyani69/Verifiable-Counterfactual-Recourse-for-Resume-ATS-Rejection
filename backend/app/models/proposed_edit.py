"""
ProposedEdit ORM model and its two junction tables.

A ProposedEdit is a single atomic recourse operation (rephrase, surface,
reorder, normalize, reorganize, remove_redundancy) with full provenance.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import Column, Float, ForeignKey, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base
from backend.app.models.enums import EditType, VerificationStatus
from backend.app.models.mixins import GUID, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.app.models.candidate_fact import CandidateFact
    from backend.app.models.job_requirement import JobRequirement
    from backend.app.models.recourse_run import RecourseRun
    from backend.app.models.resume_version import ResumeVersion


# ── Junction: ProposedEdit ↔ CandidateFact ────────────────────────────────────
proposed_edit_facts = Table(
    "proposed_edit_facts",
    Base.metadata,
    Column(
        "proposed_edit_id",
        GUID(),
        ForeignKey("proposed_edits.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "candidate_fact_id",
        GUID(),
        ForeignKey("candidate_facts.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

# ── Junction: ProposedEdit ↔ JobRequirement ───────────────────────────────────
proposed_edit_requirements = Table(
    "proposed_edit_requirements",
    Base.metadata,
    Column(
        "proposed_edit_id",
        GUID(),
        ForeignKey("proposed_edits.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "job_requirement_id",
        GUID(),
        ForeignKey("job_requirements.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ProposedEdit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    A single atomic recourse operation with full provenance.

    edit_cost        — composite [0.0, 1.0] cost (filled by Optimizer)
    score_contribution — estimated ATS score delta from applying this edit
    verification_status — starts as NeedsConfirmation; updated by Verifier
    """

    __tablename__ = "proposed_edits"

    resume_version_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("resume_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="FK → resume_versions(id) (Req 14.3)",
    )
    recourse_run_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("recourse_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="FK → recourse_runs(id) isolating runs cleanly",
    )
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_text: Mapped[str] = mapped_column(Text, nullable=False)
    edit_type: Mapped[EditType] = mapped_column(String(30), nullable=False)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        String(30),
        nullable=False,
        default=VerificationStatus.NEEDS_CONFIRMATION,
        server_default=VerificationStatus.NEEDS_CONFIRMATION.value,
    )
    edit_cost: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, doc="[0.0, 1.0] composite cost"
    )
    score_contribution: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, doc="Estimated ATS score delta"
    )

    # Relationships
    resume_version: Mapped[ResumeVersion] = relationship(
        "ResumeVersion", back_populates="proposed_edits"
    )
    recourse_run: Mapped[RecourseRun | None] = relationship(
        "RecourseRun", back_populates="edits"
    )
    evidence_facts: Mapped[list[CandidateFact]] = relationship(
        "CandidateFact", secondary=proposed_edit_facts
    )
    job_requirements: Mapped[list[JobRequirement]] = relationship(
        "JobRequirement", secondary=proposed_edit_requirements
    )

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("verification_status", VerificationStatus.NEEDS_CONFIRMATION)
        kwargs.setdefault("edit_cost", 0.0)
        kwargs.setdefault("score_contribution", 0.0)
        super().__init__(**kwargs)

    def __repr__(self) -> str:
        cost_str = f"{self.edit_cost:.3f}" if self.edit_cost is not None else "None"
        return (
            f"<ProposedEdit id={self.id} type={self.edit_type} "
            f"status={self.verification_status} cost={cost_str}>"
        )
