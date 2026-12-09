"""Unit tests for Export_Service and cross-session DB persistence."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest

from backend.app.exceptions import ResourceNotFoundError
from backend.app.models.enums import ATSDecision, EditType, VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion
from backend.app.services import export_service
from backend.app.services.ats_scorer import ScoreResult
from tests.yash_support import (
    make_session,
    seed_job_description,
    seed_resume,
    seed_resume_version,
)


def test_apply_edits_increments_version_and_preserves_original() -> None:
    with make_session() as db:
        resume = seed_resume(db, text_content="Worked on backend systems.")
        baseline = seed_resume_version(db, resume, version_number=1)
        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=baseline.id,
            original_text="Worked on backend systems.",
            proposed_text="Designed Python microservices.",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.15,
            score_contribution=0.2,
        )
        db.add(edit)
        db.commit()

        new_ver = export_service.apply_edits(
            db=db,
            base_version=baseline,
            accepted_edits=[edit],
            ats_score_val=0.72,
            decision_val="pass",
        )

        assert new_ver.version_number == 2
        assert "Designed Python microservices." in new_ver.content
        assert resume.extracted_text == "Worked on backend systems."
        assert baseline.content == "Worked on backend systems."
        assert baseline.version_number == 1


def test_export_txt_and_pdf_return_valid_bytes() -> None:
    version = ResumeVersion(
        id=uuid.uuid4(),
        original_resume_id=uuid.uuid4(),
        version_number=2,
        content="Jane Doe\nBuilt Python & FastAPI <services>.",
        ats_score=0.75,
        decision=ATSDecision.PASS,
    )

    txt_bytes = export_service.export_txt(version)
    assert txt_bytes.decode("utf-8") == version.content

    pdf_bytes = export_service.export_pdf(version)
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 100


def test_accept_recourse_creates_version_and_experiment_run() -> None:
    with make_session() as db:
        resume = seed_resume(db, text_content="Worked on backend APIs.")
        jd = seed_job_description(db, text_content="Need Python backend APIs.")
        baseline = seed_resume_version(
            db, resume, version_number=1, score=0.35, decision="fail"
        )
        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=baseline.id,
            original_text="Worked on backend APIs.",
            proposed_text="Built Python backend APIs.",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.SUPPORTED,
            edit_cost=0.18,
            score_contribution=0.25,
        )
        db.add(edit)
        db.commit()

        fake_score = ScoreResult(
            total_score=0.68,
            skill_overlap_score=0.7,
            semantic_similarity_score=0.66,
            weights={"skill_overlap": 0.5, "sbert": 0.5},
            threshold=0.5,
            decision="pass",
        )

        with patch("backend.app.services.export_service.ats_score", return_value=fake_score):
            new_ver, run = export_service.accept_recourse(
                db=db,
                resume_version_id=baseline.id,
                accepted_edit_ids=[edit.id],
                job_description_id=jd.id,
                baseline_method="proposed",
            )

        assert new_ver.version_number == 2
        assert new_ver.ats_score == pytest.approx(0.68)
        assert new_ver.decision == "pass"
        assert run is not None
        assert run.decision_flipped is True
        assert run.final_score == pytest.approx(0.68)
        assert run.total_edit_cost == pytest.approx(0.18)


def test_accept_recourse_missing_version_raises() -> None:
    with make_session() as db, pytest.raises(ResourceNotFoundError):
        export_service.accept_recourse(
            db=db,
            resume_version_id=uuid.uuid4(),
            accepted_edit_ids=[],
        )


def test_export_failed_error_attributes() -> None:
    err = export_service.ExportFailedError("PDF serialization failed")
    assert err.code == "EXPORT_FAILED"
    assert err.http_status == 500
    assert "PDF serialization failed" in err.message


def test_to_explanation_card_response_shape() -> None:
    from backend.app.routers.recourse import _to_explanation_card_response

    with make_session() as db:
        resume = seed_resume(db, text_content="Built APIs")
        baseline = seed_resume_version(db, resume)
        edit = ProposedEdit(
            id=uuid.uuid4(),
            resume_version_id=baseline.id,
            original_text="Built APIs",
            proposed_text="Built Python APIs",
            edit_type=EditType.REPHRASE,
            verification_status=VerificationStatus.NEEDS_CONFIRMATION,
            edit_cost=0.12,
            score_contribution=0.1,
        )
        db.add(edit)
        db.commit()

        card = _to_explanation_card_response(edit)
        assert card.edit_id == edit.id
        assert card.prose_description
        assert card.ats_improvement_reason
        assert card.evidence_claim_texts == []
        assert card.requirement_texts == []
        assert card.can_confirm is True
        assert card.can_reject is True
