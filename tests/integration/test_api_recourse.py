"""Integration tests for recourse generation, verification, and edit-status endpoints.
(Task 17 — Yash)
"""

import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.exceptions import ResourceNotFoundError
from backend.app.main import app
from backend.app.models.enums import EditType, VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.services import recourse_engine
from backend.app.services import verifier as verifier_svc
from tests.yash_support import (
    make_session,
    seed_job_description,
    seed_resume,
    seed_resume_version,
)


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[TestClient, Session], None, None]:
    with make_session() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                yield client, db
        finally:
            app.dependency_overrides.pop(get_db, None)


def test_recourse_infeasible_path(
    api: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = api
    resume = seed_resume(db)
    jd = seed_job_description(db)
    rv = seed_resume_version(db, resume)
    db.commit()

    def _fake_generate(
        db: Session,
        resume_version_id: uuid.UUID,
        job_description_id: uuid.UUID,
    ) -> tuple[list[ProposedEdit], str, str, str]:
        del db, resume_version_id, job_description_id
        empty_edits: list[ProposedEdit] = []
        return empty_edits, "infeasible", "threshold", "No facts."

    # Make recourse engine return infeasible
    monkeypatch.setattr(recourse_engine, "generate", _fake_generate)

    resp = client.post(
        "/api/recourse/generate",
        json={
            "resume_version_id": str(rv.id),
            "job_description_id": str(jd.id),
        },
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["status"] == "infeasible"
    assert data["partial_result"] is not None
    assert data["partial_result"]["edits"] == []


def test_verify_recourse(
    api: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = api
    resume = seed_resume(db)
    rv = seed_resume_version(db, resume)
    db.commit()

    def _empty_verify_batch(
        db: Session,
        resume_version_id: uuid.UUID,
        llm_config: verifier_svc.LLMConfig | None = None,
    ) -> list[verifier_svc.VerificationReport]:
        del db, resume_version_id, llm_config
        empty_reports: list[verifier_svc.VerificationReport] = []
        return empty_reports

    monkeypatch.setattr(verifier_svc, "verify_batch", _empty_verify_batch)

    resp = client.post(f"/api/recourse/{rv.id}/verify")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["verification_reports"] == []


def test_verify_recourse_not_found(
    api: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = api
    bad_id = uuid.uuid4()

    def _missing_verify_batch(
        db: Session,
        resume_version_id: uuid.UUID,
        llm_config: verifier_svc.LLMConfig | None = None,
    ) -> list[verifier_svc.VerificationReport]:
        del db, llm_config
        raise ResourceNotFoundError("ResumeVersion", str(resume_version_id))

    monkeypatch.setattr(verifier_svc, "verify_batch", _missing_verify_batch)

    resp = client.post(f"/api/recourse/{bad_id}/verify")
    assert resp.status_code == 404


def test_patch_edit_status_confirm(
    api: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = api
    resume = seed_resume(db)
    rv = seed_resume_version(db, resume)
    edit_id = uuid.uuid4()

    # Build a stub ProposedEdit with Needs Confirmation
    stub_edit = ProposedEdit(
        id=edit_id,
        resume_version_id=rv.id,
        original_text="old",
        proposed_text="new",
        edit_type=EditType.REPHRASE,
        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
        edit_cost=0.1,
        score_contribution=0.05,
    )
    db.add(stub_edit)
    db.commit()

    resp = client.patch(
        f"/api/recourse/edits/{edit_id}/status",
        json={"action": "confirm"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["verification_status"] == "Supported"
    assert data["action_applied"] == "confirm"


def test_patch_edit_status_reject(api: tuple[TestClient, Session]) -> None:
    client, db = api
    resume = seed_resume(db)
    rv = seed_resume_version(db, resume)
    edit_id = uuid.uuid4()

    stub_edit = ProposedEdit(
        id=edit_id,
        resume_version_id=rv.id,
        original_text="old",
        proposed_text="new",
        edit_type=EditType.REPHRASE,
        verification_status=VerificationStatus.NEEDS_CONFIRMATION,
        edit_cost=0.1,
        score_contribution=0.05,
    )
    db.add(stub_edit)
    db.commit()

    resp = client.patch(
        f"/api/recourse/edits/{edit_id}/status",
        json={"action": "reject"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["action_applied"] == "reject"


def test_patch_edit_invalid_action(api: tuple[TestClient, Session]) -> None:
    client, _ = api
    resp = client.patch(
        f"/api/recourse/edits/{uuid.uuid4()}/status",
        json={"action": "destroy"},
    )
    assert resp.status_code == 422



def _make_db_edit(
    db: Session,
    rv: Any,
    *,
    original_text: str,
    proposed_text: str,
    status: VerificationStatus,
) -> ProposedEdit:
    edit = ProposedEdit(
        id=uuid.uuid4(),
        resume_version_id=rv.id,
        original_text=original_text,
        proposed_text=proposed_text,
        edit_type=EditType.REPHRASE,
        verification_status=status,
        edit_cost=0.1,
        score_contribution=0.05,
    )
    db.add(edit)
    return edit


def test_accept_strict_policy_and_run_isolation(api: tuple[TestClient, Session]) -> None:
    """Rejects unsafe/duplicate/cross-run/unresolved edits on accept."""
    client, db = api
    resume = seed_resume(db, text_content="Alex Rivera\nSkills\nPython, SQL")
    rv1 = seed_resume_version(db, resume, version_number=1)
    rv_other = seed_resume_version(db, resume, version_number=2)
    jd = seed_job_description(db, text_content="Python and SQL developer required.")

    from backend.app.models.enums import VerificationStatus
    from backend.app.models.recourse_run import RecourseRun

    run1 = RecourseRun(
        id=uuid.uuid4(),
        resume_version_id=rv1.id,
        original_resume_id=resume.id,
        job_description_id=jd.id,
        status="feasible",
    )
    run2 = RecourseRun(
        id=uuid.uuid4(),
        resume_version_id=rv1.id,
        original_resume_id=resume.id,
        job_description_id=jd.id,
        status="feasible",
    )
    db.add_all([run1, run2])
    db.flush()

    e_supported = _make_db_edit(
        db,
        rv1,
        original_text="Python",
        proposed_text="Python, SQL",
        status=VerificationStatus.SUPPORTED,
    )
    e_supported.recourse_run_id = run1.id

    e_unsupported = _make_db_edit(
        db,
        rv1,
        original_text="SQL",
        proposed_text="Kubernetes",
        status=VerificationStatus.UNSUPPORTED,
    )
    e_unsupported.recourse_run_id = run1.id

    e_needs = _make_db_edit(
        db,
        rv1,
        original_text="SQL",
        proposed_text="PostgreSQL",
        status=VerificationStatus.NEEDS_CONFIRMATION,
    )
    e_needs.recourse_run_id = run1.id

    e_partial = _make_db_edit(
        db,
        rv1,
        original_text="Python",
        proposed_text="FastAPI",
        status=VerificationStatus.PARTIALLY_SUPPORTED,
    )
    e_partial.recourse_run_id = run1.id

    e_wrong_rv = _make_db_edit(
        db,
        rv_other,
        original_text="Python",
        proposed_text="Go",
        status=VerificationStatus.SUPPORTED,
    )
    e_wrong_run = _make_db_edit(
        db, rv1, original_text="SQL", proposed_text="MySQL", status=VerificationStatus.SUPPORTED
    )
    e_wrong_run.recourse_run_id = run2.id
    db.commit()

    # Empty edit_ids -> 422
    assert client.post(f"/api/recourse/{rv1.id}/accept", json={"edit_ids": []}).status_code == 422
    # Duplicate edit_ids -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_supported.id), str(e_supported.id)]},
        ).status_code
        == 422
    )
    # Cross-version -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_wrong_rv.id)]},
        ).status_code
        == 422
    )
    # Cross-run -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_wrong_run.id)], "recourse_run_id": str(run1.id)},
        ).status_code
        == 422
    )
    # Unsupported -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_unsupported.id)]},
        ).status_code
        == 422
    )
    # Unresolved Needs Confirmation -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_needs.id)]},
        ).status_code
        == 422
    )
    # Partially Supported without override -> 422
    assert (
        client.post(
            f"/api/recourse/{rv1.id}/accept",
            json={"edit_ids": [str(e_partial.id)]},
        ).status_code
        == 422
    )

    # Supported + explicitly overridden Partial -> 201 and logs applied_edit_ids
    ok = client.post(
        f"/api/recourse/{rv1.id}/accept",
        json={
            "edit_ids": [str(e_supported.id), str(e_partial.id)],
            "recourse_run_id": str(run1.id),
            "allow_partially_supported": True,
            "job_description_id": str(jd.id),
            "log_experiment": False,
        },
    )
    assert ok.status_code == 201
    assert ok.json()["data"]["version_number"] == rv_other.version_number + 1


def test_llm_status_and_mocked_refine_wording(
    api: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /api/llm/status reports local mode; refine-wording works with mocked OpenAI."""
    client, db = api
    status_resp = client.get("/api/llm/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["data"]["enabled"] is False

    resume = seed_resume(db, text_content="Alex Rivera\nBuilt Python APIs")
    rv1 = seed_resume_version(db, resume)
    jd = seed_job_description(db, text_content="Need Python FastAPI developer")
    db.commit()

    # Disabled mode blocks external refinement cleanly
    disabled_resp = client.post(
        "/api/recourse/refine-wording",
        json={
            "resume_version_id": str(rv1.id),
            "job_description_id": str(jd.id),
        },
    )
    assert disabled_resp.status_code == 409

    # Mocked OpenAI refinement succeeds without any real API call
    from backend.app.services import llm_service
    from backend.app.services.llm_service import LLMMetadata, LLMRefinementOutput

    mocked_out = (
        LLMRefinementOutput(
            refined_text="Developed maintainable backend APIs in Python",
            cited_fact_ids=[],
            changes_made="Tightened clarity without adding claims.",
        ),
        LLMMetadata(
            provider="openai",
            model="gpt-4o-mini",
            prompt_tokens=90,
            completion_tokens=30,
            total_tokens=120,
            duration_ms=42.0,
            estimated_cost_usd=0.0001,
            prompt_version="wording-refine-v1",
        ),
    )
    def _fake_refine(**_kw: Any) -> tuple[LLMRefinementOutput, LLMMetadata]:
        return mocked_out

    monkeypatch.setattr(llm_service, "refine_resume_wording", _fake_refine)
    ok_resp = client.post(
        "/api/recourse/refine-wording",
        json={
            "resume_version_id": str(rv1.id),
            "job_description_id": str(jd.id),
            "selected_text": "Built Python APIs",
        },
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()["data"]
    assert data["refined_text"] == "Developed maintainable backend APIs in Python"
    assert data["token_usage"]["total_tokens"] == 120
