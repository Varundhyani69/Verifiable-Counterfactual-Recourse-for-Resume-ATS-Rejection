"""Integration tests for experiment logger endpoints (Task 17 — Yash)."""

import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.main import app
from tests.yash_support import make_session, seed_job_description, seed_resume


@pytest.fixture
def api(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, Session], None, None]:
    del monkeypatch
    with make_session() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                yield client, db
        finally:
            app.dependency_overrides.pop(get_db, None)


def _experiment_payload(resume_id: str, jd_id: str) -> dict[str, Any]:
    return {
        "resume_id": resume_id,
        "job_description_id": jd_id,
        "model_configuration": {"sbert_model": "all-MiniLM-L6-v2"},
        "baseline_method": "original_resume",
        "original_score": 0.4,
        "final_score": 0.72,
        "threshold": 0.5,
        "decision_flipped": True,
        "total_edit_cost": 0.3,
        "grounding_metrics": {
            "evidence_grounding_rate": 0.8,
            "unsupported_claim_rate": 0.1,
            "original_fact_preservation_rate": 0.9,
        },
        "random_seed": 42,
        "edit_ids": [],
    }


def test_create_experiment_valid(api: tuple[TestClient, Session]) -> None:
    client, db = api
    resume = seed_resume(db)
    jd = seed_job_description(db)
    db.commit()

    resp = client.post(
        "/api/experiments",
        json=_experiment_payload(str(resume.id), str(jd.id)),
    )
    assert resp.status_code == 201
    assert "id" in resp.json()["data"]


def test_get_experiment(api: tuple[TestClient, Session]) -> None:
    client, db = api
    resume = seed_resume(db)
    jd = seed_job_description(db)
    db.commit()

    created = client.post(
        "/api/experiments",
        json=_experiment_payload(str(resume.id), str(jd.id)),
    )
    assert created.status_code == 201
    run_id = created.json()["data"]["id"]

    fetched = client.get(f"/api/experiments/{run_id}")
    assert fetched.status_code == 200
    data = fetched.json()["data"]
    assert data["id"] == run_id
    assert data["baseline_method"] == "original_resume"
    assert data["original_score"] == 0.4


def test_create_experiment_invalid_baseline_method(
    api: tuple[TestClient, Session],
) -> None:
    client, db = api
    resume = seed_resume(db)
    jd = seed_job_description(db)
    db.commit()

    payload = _experiment_payload(str(resume.id), str(jd.id))
    payload["baseline_method"] = "nonexistent"

    resp = client.post("/api/experiments", json=payload)
    assert resp.status_code == 422


def test_create_experiment_missing_required_field(
    api: tuple[TestClient, Session],
) -> None:
    client, db = api
    resume = seed_resume(db)
    jd = seed_job_description(db)
    db.commit()

    payload = _experiment_payload(str(resume.id), str(jd.id))
    del payload["grounding_metrics"]

    resp = client.post("/api/experiments", json=payload)
    assert resp.status_code == 422


def test_get_experiment_not_found(api: tuple[TestClient, Session]) -> None:
    client, _ = api
    resp = client.get(f"/api/experiments/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_run_baselines_generates_original_and_heuristic_baseline(
    api: tuple[TestClient, Session],
) -> None:
    client, db = api
    resume = seed_resume(db, text_content="Alex Rivera\nSkills\npy, SQL")
    jd = seed_job_description(db, text_content="Python, Docker, and Kubernetes required.")
    db.commit()

    resp = client.post(
        "/api/experiments/run-baselines",
        json={
            "resume_id": str(resume.id),
            "job_description_id": str(jd.id),
            "threshold": 0.5,
        },
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["created_count"] == 2
    methods = {r["baseline_method"] for r in data["runs"]}
    assert methods == {"original_resume", "heuristic_baseline"}

    # Idempotent on repeat call with same config
    resp2 = client.post(
        "/api/experiments/run-baselines",
        json={
            "resume_id": str(resume.id),
            "job_description_id": str(jd.id),
            "threshold": 0.5,
        },
    )
    assert resp2.status_code == 200
    assert resp2.json()["data"]["created_count"] == 0



def test_run_baselines_with_mocked_openai_generates_genuine_llm_baseline(
    api: tuple[TestClient, Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When include_llm=true and OpenAI is mocked, genuine generic_llm run logs tokens and cost."""
    from backend.app.services import llm_service
    from backend.app.services.llm_service import LLMMetadata, LLMRewriteEdit, LLMRewriteOutput

    client, db = api
    resume = seed_resume(db, text_content="Alex Rivera\nSkills\nPython, SQL")
    jd = seed_job_description(db, text_content="Python, Docker, Kubernetes required.")
    db.commit()

    def _fake_llm_status(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {
            "llm_enabled": True,
            "provider": "openai",
            "model": "gpt-4o-mini",
            "api_key_present": True,
            "ready": True,
            "disclosure": "mocked",
        }

    def _fake_rewrite(**_kw: Any) -> tuple[LLMRewriteOutput, LLMMetadata]:
        return (
            LLMRewriteOutput(
                revised_resume="Alex Rivera\nSkills\nPython, SQL, Docker, Kubernetes",
                edits=[
                    LLMRewriteEdit(
                        original_text="Python, SQL",
                        proposed_text="Python, SQL, Docker, Kubernetes",
                        edit_type="rephrase",
                    )
                ],
            ),
            LLMMetadata(
                provider="openai",
                model="gpt-4o-mini",
                prompt_tokens=200,
                completion_tokens=60,
                total_tokens=260,
                duration_ms=110.5,
                estimated_cost_usd=0.000066,
                prompt_version="baseline-rewrite-v1",
            ),
        )

    monkeypatch.setattr(llm_service, "resolve_llm_status", _fake_llm_status)
    monkeypatch.setattr(llm_service, "generate_llm_baseline_rewrite", _fake_rewrite)

    resp = client.post(
        "/api/experiments/run-baselines",
        json={
            "resume_id": str(resume.id),
            "job_description_id": str(jd.id),
            "threshold": 0.5,
            "include_llm": True,
        },
    )
    assert resp.status_code == 201
    runs = resp.json()["data"]["runs"]
    by_method = {r["baseline_method"]: r for r in runs}
    assert set(by_method.keys()) == {"original_resume", "heuristic_baseline", "generic_llm"}
    llm_run = by_method["generic_llm"]
    assert llm_run["token_usage"]["total_tokens"] == 260
    assert llm_run["estimated_cost_usd"] == pytest.approx(0.000066)
    assert llm_run["model_configuration"]["llm_provider"] == "openai"
