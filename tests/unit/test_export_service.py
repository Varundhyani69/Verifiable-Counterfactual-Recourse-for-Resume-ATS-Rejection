"""Unit tests for Export Service (apply_edits, export_txt, export_pdf)."""

from __future__ import annotations

import uuid
from typing import Any, cast
from unittest.mock import patch

import pytest

from backend.app.exceptions import ExportFailedError, ResourceNotFoundError
from backend.app.models.enums import ATSDecision, EditType, VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion
from backend.app.services import export_service
from tests.yash_support import make_session, seed_resume, seed_resume_version


def test_apply_edits_creates_new_version_and_preserves_original() -> None:
    """Applying edits increments version_number and keeps v1 & ResumeDocument untouched."""
    with make_session() as db:
        resume = seed_resume(
            db,
            text_content=(
                "Alex Rivera\nSummary\nBuilt py backend APIs.\n\n"
                "Skills\nPython, SQL"
            ),
        )
        rv1 = seed_resume_version(db, resume)
        rv1_original_content = rv1.content

        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=rv1.id,
            original_text="py",
            proposed_text="Python",
            edit_type=EditType.NORMALIZE_TERMINOLOGY,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.1,
            score_contribution=0.05,
        )
        db.add(edit)
        db.commit()

        rv2 = export_service.apply_edits(
            db=db,
            base_version=rv1,
            accepted_edits=[edit],
        )

        assert rv2.id != rv1.id
        assert rv2.version_number == rv1.version_number + 1
        assert "Python backend APIs" in rv2.content

        # Original document and v1 baseline remain byte-for-byte unchanged
        db.refresh(resume)
        db.refresh(rv1)
        assert rv1.content == rv1_original_content
        assert resume.extracted_text == rv1_original_content


def test_apply_edits_skips_unsupported_and_handles_reorganize() -> None:
    with make_session() as db:
        resume = seed_resume(
            db,
            text_content="Summary\nDev\n\nSkills\nPython, SQL",
        )
        rv1 = seed_resume_version(db, resume)
        unsupported_edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=rv1.id,
            original_text="Dev",
            proposed_text="Principal Quantum Architect",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.UNSUPPORTED,
            edit_cost=0.5,
            score_contribution=0.1,
        )
        reorg_edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=rv1.id,
            original_text="Section order: Summary, Skills",
            proposed_text="Move 'Skills' before 'Summary'",
            edit_type=EditType.REORGANIZE_SECTIONS,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.1,
            score_contribution=0.04,
        )
        db.add_all([unsupported_edit, reorg_edit])
        db.commit()

        rv2 = export_service.apply_edits(
            db=db,
            base_version=rv1,
            accepted_edits=[unsupported_edit, reorg_edit],
        )
        assert "Principal Quantum Architect" not in rv2.content
        assert rv2.content.index("Skills") < rv2.content.index("Summary")


def test_export_txt_and_pdf_return_valid_bytes() -> None:
    with make_session() as db:
        resume = seed_resume(
            db,
            text_content="Alex Rivera\n\nSkills\nPython & FastAPI <REST>",
        )
        rv1 = seed_resume_version(db, resume)
        rv1.ats_score = 0.72
        rv1.decision = ATSDecision.PASS
        db.commit()

        txt_bytes = export_service.export_txt(rv1)
        assert isinstance(txt_bytes, bytes)
        assert b"Alex Rivera" in txt_bytes

        pdf_bytes = export_service.export_pdf(rv1)
        assert isinstance(pdf_bytes, bytes)
        assert pdf_bytes.startswith(b"%PDF")


def test_export_failure_raises_export_failed_error() -> None:
    bad_version = ResumeVersion(
        id=uuid.uuid4(),
        original_resume_id=uuid.uuid4(),
        version_number=1,
        content=cast(Any, None),
    )
    with pytest.raises(ExportFailedError):
        export_service.export_txt(bad_version)

    with (
        patch("reportlab.platypus.SimpleDocTemplate.build", side_effect=RuntimeError("boom")),
        pytest.raises(ExportFailedError),
    ):
        rv = ResumeVersion(
            id=uuid.uuid4(),
            original_resume_id=uuid.uuid4(),
            version_number=1,
            content="Valid content",
        )
        export_service.export_pdf(rv)


def test_get_version_not_found() -> None:
    with make_session() as db, pytest.raises(ResourceNotFoundError):
        export_service.get_version(db=db, version_id=uuid.uuid4())



def test_render_report_tracks_skipped_and_unicode_pdf() -> None:
    """Shared renderer reports skipped edits transparently and PDF normalizes Unicode cleanly."""
    with make_session() as db:
        resume = seed_resume(
            db,
            text_content=(
                "Alex Rivera — Principal Engineer\nExperience\n"
                "• Built Python™ APIs — low latency."
            ),
        )
        rv1 = seed_resume_version(db, resume)

        missing_span_edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=rv1.id,
            original_text="nonexistent line",
            proposed_text="updated line",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.1,
            score_contribution=0.05,
        )
        text, applied_ids, skipped = export_service.render_revised_text_with_report(
            rv1.content, [missing_span_edit]
        )
        assert applied_ids == []
        assert len(skipped) == 1
        assert skipped[0]["reason"] == "original_text_not_found"

        pdf_bytes = export_service.export_pdf(rv1)
        assert pdf_bytes.startswith(b"%PDF")


def test_apply_edits_rolls_back_on_ats_rescore_failure() -> None:
    """Failed ATS rescoring during apply_edits raises ScoringError without persisting v2."""
    from backend.app.exceptions import ScoringError

    with make_session() as db:
        resume = seed_resume(db, text_content="Alex Rivera\nSkills\nPython")
        rv1 = seed_resume_version(db, resume)

        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=rv1.id,
            original_text="Python",
            proposed_text="Python, SQL",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.1,
            score_contribution=0.05,
        )
        db.add(edit)
        db.commit()

        with (
            patch(
                "backend.app.services.ats_scorer.score",
                side_effect=RuntimeError("SBERT crashed"),
            ),
            pytest.raises(ScoringError),
        ):
            export_service.apply_edits(
                db=db,
                base_version=rv1,
                accepted_edits=[edit],
                jd_text="Need Python and SQL",
            )

        versions = db.query(ResumeVersion).filter_by(original_resume_id=resume.id).all()
        assert len(versions) == 1
