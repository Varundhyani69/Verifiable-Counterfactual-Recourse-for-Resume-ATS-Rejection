"""
CandidateFact ORM model.

Represents a single discrete claim extracted from a candidate's resume.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database import Base
from backend.app.models.enums import ClaimType, VerificationStatus
from backend.app.models.mixins import GUID, TimestampMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from backend.app.models.resume_document import ResumeDocument


class CandidateFact(UUIDPrimaryKeyMixin, TimestampMixin, UpdatedAtMixin, Base):
    """
    A discrete, sourced claim extracted from a candidate's resume.

    claim_text          — current (editable) text; may be updated by candidate
    original_claim_text — set once at creation; never mutated (audit trail)
    source_span         — {start: int, end: int} character offsets
    metadata_           — JSON bag for related skill/project/experience links
    """

    __tablename__ = "candidate_facts"

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True
    )
    claim_text: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Current claim text (max 2000 chars enforced by service)"
    )
    original_claim_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        doc="Immutable original text set at creation time",
    )
    claim_type: Mapped[ClaimType] = mapped_column(
        String(20), nullable=False
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("resume_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="FK → resume_documents(id) ON DELETE CASCADE",
    )
    source_span: Mapped[dict[str, int]] = mapped_column(
        JSON, nullable=False, doc="{start: int, end: int}", server_default="{}"
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        String(30),
        nullable=False,
        default=VerificationStatus.NEEDS_CONFIRMATION,
        server_default=VerificationStatus.NEEDS_CONFIRMATION.value,
    )
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
        default=dict,
        server_default="{}",
        doc="Related skills, projects, experience associations",
    )

    # Relationships
    source_document: Mapped[ResumeDocument] = relationship(
        "ResumeDocument",
        back_populates="candidate_facts",
    )

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("verification_status", VerificationStatus.NEEDS_CONFIRMATION)
        super().__init__(**kwargs)

    def __repr__(self) -> str:
        return (
            f"<CandidateFact id={self.id} type={self.claim_type} "
            f"status={self.verification_status}>"
        )
