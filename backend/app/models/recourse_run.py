"""
RecourseRun ORM model for isolated, auditable optimization & verification sessions.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base
from backend.app.models.mixins import GUID, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.app.models.proposed_edit import ProposedEdit


class RecourseRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent isolation boundary for a single recourse generation/verification/accept run."""

    __tablename__ = "recourse_runs"

    resume_version_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("resume_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    original_resume_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("resume_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_description_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("job_descriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ats_config: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default="{}"
    )
    optimization_config: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default="{}"
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="feasible")
    baseline_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    projected_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_edit_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    constraints_violated: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    verification_reports: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    accepted_version_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        ForeignKey("resume_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    edits: Mapped[list[ProposedEdit]] = relationship(
        "ProposedEdit",
        back_populates="recourse_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def mark_completed(self) -> None:
        self.completed_at = datetime.now(UTC)

