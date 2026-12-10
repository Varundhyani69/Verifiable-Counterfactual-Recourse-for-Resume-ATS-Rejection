"""End-to-end tests covering full workflow from ingestion to export and experiment logging."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from backend.app.database import get_db
from backend.app.main import app
from tests.yash_support import make_session


def test_full_happy_path_workflow() -> None:
    """Exercise all 11 workflow steps end-to-end using real NLP/ML models."""
    sample_resume = (
        "Alex Rivera\n"
        "Backend Software Engineer\n\n"
        "Summary\n"
        "Software engineer with 3 years experience in py and SQL.\n\n"
        "Experience\n"
        "Backend Developer at FinTech Solutions (2023-2026)\n"
        "- Developed and implemented microservices using py, FastAPI, and PostgreSQL.\n"
        "- Built automated CI/CD workflows with Docker and GitHub Actions.\n\n"
        "Skills\n"
        "py, FastAPI, SQL, PostgreSQL, Docker, Git, REST API"
    )
    sample_jd = (
        "Senior Backend Engineer\n"
        "Required:\n"
        "- 3+ years of production experience with Python and FastAPI.\n"
        "- Strong proficiency in SQL and PostgreSQL.\n"
        "- Experience with Docker and CI/CD pipelines."
    )

    candidate_id = str(uuid.uuid4())
    with make_session() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                # 1. Submit manual resume (triggers spaCy evidence extraction)
                r1 = client.post(
                    "/api/resumes/manual",
                    json={"text": sample_resume, "candidate_id": candidate_id},
                )
                assert r1.status_code == 201
                resume_id = r1.json()["data"]["id"]

                # 2. Retrieve resume
                r2 = client.get(f"/api/resumes/{resume_id}")
                assert r2.status_code == 200
                assert r2.json()["data"]["extracted_text"] == sample_resume

                # 3. Get candidate evidence facts
                r3 = client.get(f"/api/candidates/{candidate_id}/evidence")
                assert r3.status_code == 200
                facts = r3.json()["data"]["facts"]
                assert len(facts) > 0
                assert all(f["verification_status"] == "Needs Confirmation" for f in facts)

                # 4. Patch one fact to Supported
                r4 = client.patch(
                    f"/api/candidates/{candidate_id}/evidence/{facts[0]['id']}",
                    json={"verification_status": "Supported"},
                )
                assert r4.status_code == 200
                assert r4.json()["data"]["verification_status"] == "Supported"

                # 5. Analyze JD
                r5 = client.post("/api/job-descriptions", json={"text": sample_jd})
                assert r5.status_code == 201
                jd_id = r5.json()["data"]["id"]
                assert len(r5.json()["data"]["requirements"]) > 0

                # 6. Run ATS analysis (v1)
                r6 = client.post(
                    "/api/analysis",
                    json={
                        "resume_id": resume_id,
                        "job_description_id": jd_id,
                        "scoring_config": {
                            "skill_overlap_weight": 0.5,
                            "sbert_weight": 0.5,
                            "threshold": 0.45,
                        },
                    },
                )
                assert r6.status_code == 201
                rv_id = r6.json()["data"]["resume_version_id"]

                # 7. Generate recourse edits
                r7 = client.post(
                    "/api/recourse/generate",
                    json={
                        "resume_version_id": rv_id,
                        "job_description_id": jd_id,
                        "optimization_config": {
                            "levenshtein_weight": 0.25,
                            "changed_statements_weight": 0.25,
                            "semantic_change_weight": 0.25,
                            "moved_sections_weight": 0.25,
                            "threshold": 0.45,
                        },
                    },
                )
                assert r7.status_code == 201
                rec_data = r7.json()["data"]
                edits = (
                    rec_data.get("accepted_edits")
                    or rec_data.get("partial_result", {}).get("edits", [])
                )

                # 8. Verify edits with real spaCy + CrossEncoder NLI pipeline
                recourse_id = rec_data["recourse_id"]
                r8 = client.post(f"/api/recourse/{rv_id}/verify?recourse_run_id={recourse_id}")
                assert r8.status_code == 200
                reports = r8.json()["data"]["verification_reports"]
                assert len(reports) >= len(edits)

                # Resolve Needs Confirmation edits before strict acceptance
                by_edit_id = {r["edit_id"]: r["assigned_status"] for r in reports}
                eligible_ids: list[str] = []
                for e in edits:
                    eid = e["id"]
                    st = by_edit_id.get(eid, e.get("verification_status", "Needs Confirmation"))
                    if st == "Needs Confirmation":
                        patch_r = client.patch(
                            f"/api/recourse/edits/{eid}/status",
                            json={"action": "confirm"},
                        )
                        assert patch_r.status_code == 200
                        eligible_ids.append(eid)
                    elif st != "Unsupported":
                        eligible_ids.append(eid)

                # 9. Accept recourse edits -> creates v2 + ExperimentRun
                r9 = client.post(
                    f"/api/recourse/{rv_id}/accept",
                    json={
                        "edit_ids": eligible_ids,
                        "recourse_run_id": recourse_id,
                        "allow_partially_supported": True,
                        "job_description_id": jd_id,
                        "threshold": 0.45,
                        "log_experiment": True,
                    },
                )
                assert r9.status_code == 201
                accept_data = r9.json()["data"]
                assert accept_data["version_number"] == 2
                v2_id = accept_data["resume_version_id"]
                run_id = accept_data["experiment_run_id"]
                assert run_id is not None

                # 10. Download txt and pdf exports and inspect actual file contents
                r10_txt = client.get(f"/api/resumes/versions/{v2_id}/download?format=txt")
                assert r10_txt.status_code == 200
                txt_decoded = r10_txt.content.decode("utf-8")
                assert len(txt_decoded) > 0
                assert txt_decoded == accept_data["content"]

                r10_pdf = client.get(f"/api/resumes/versions/{v2_id}/download?format=pdf")
                assert r10_pdf.status_code == 200
                assert r10_pdf.content.startswith(b"%PDF")
                assert len(r10_pdf.content) > 500

                # 11. Retrieve logged experiment run
                r11 = client.get(f"/api/experiments/{run_id}")
                assert r11.status_code == 200
                assert r11.json()["data"]["id"] == run_id
        finally:
            app.dependency_overrides.pop(get_db, None)


def test_infeasible_all_unsupported_workflow() -> None:
    """Setting all CandidateFacts to Unsupported forces infeasible all_unsupported."""
    candidate_id = str(uuid.uuid4())
    with make_session() as db:
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                r1 = client.post(
                    "/api/resumes/manual",
                    json={
                        "text": "Alex Rivera worked at FinTech Solutions building Python APIs.",
                        "candidate_id": candidate_id,
                    },
                )
                assert r1.status_code == 201
                resume_id = r1.json()["data"]["id"]

                facts_resp = client.get(f"/api/candidates/{candidate_id}/evidence")
                facts = facts_resp.json()["data"]["facts"]
                for fact in facts:
                    patch_resp = client.patch(
                        f"/api/candidates/{candidate_id}/evidence/{fact['id']}",
                        json={"verification_status": "Unsupported"},
                    )
                    assert patch_resp.status_code == 200

                jd_id = client.post(
                    "/api/job-descriptions",
                    json={"text": "Required: Python and FastAPI experience."},
                ).json()["data"]["id"]

                rv_id = client.post(
                    "/api/analysis",
                    json={"resume_id": resume_id, "job_description_id": jd_id},
                ).json()["data"]["resume_version_id"]

                rec_resp = client.post(
                    "/api/recourse/generate",
                    json={"resume_version_id": rv_id, "job_description_id": jd_id},
                )
                assert rec_resp.status_code == 201
                rec = rec_resp.json()["data"]
                assert rec["status"] == "infeasible"
                assert rec["reason"] == "all_unsupported"
                assert rec["constraints_violated"]
                assert rec["partial_result"] is not None
        finally:
            app.dependency_overrides.pop(get_db, None)
