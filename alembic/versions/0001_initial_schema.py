"""Initial schema — all domain model tables

Revision ID: 0001
Revises:
Create Date: 2026-10-02

Creates:
  - resume_documents
  - candidate_facts         (FK → resume_documents ON DELETE CASCADE)
  - job_descriptions
  - job_requirements        (FK → job_descriptions ON DELETE CASCADE)
  - resume_versions         (UNIQUE(original_resume_id, version_number))
  - proposed_edits          (FK → resume_versions ON DELETE CASCADE)
  - proposed_edit_facts     (junction)
  - proposed_edit_requirements (junction)
  - experiment_runs
  - experiment_run_edits    (junction)
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── resume_documents ──────────────────────────────────────────────────────
    op.create_table(
        "resume_documents",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=False),
        sa.Column("filename", sa.String(255), nullable=True),
        sa.Column(
            "document_type",
            sa.String(10),
            nullable=False,
        ),
        sa.Column("extracted_text", sa.Text(), nullable=False),
        sa.Column("source_spans", sa.JSON(), nullable=False,
                  server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_resume_documents"),
    )
    op.create_index("ix_resume_documents_candidate_id",
                    "resume_documents", ["candidate_id"])

    # ── candidate_facts ───────────────────────────────────────────────────────
    op.create_table(
        "candidate_facts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=False),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("original_claim_text", sa.Text(), nullable=False),
        sa.Column(
            "claim_type",
            sa.String(20),
            nullable=False,
        ),
        sa.Column("source_document_id", sa.String(36), nullable=False),
        sa.Column("source_span", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "verification_status",
            sa.String(30),
            nullable=False,
            server_default="Needs Confirmation",
        ),
        sa.Column("metadata", sa.JSON(), nullable=False,
                  server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_candidate_facts"),
        sa.ForeignKeyConstraint(
            ["source_document_id"], ["resume_documents.id"],
            name="fk_candidate_facts_source_document",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_candidate_facts_candidate_id",
                    "candidate_facts", ["candidate_id"])
    op.create_index("ix_candidate_facts_source_document_id",
                    "candidate_facts", ["source_document_id"])

    # ── job_descriptions ──────────────────────────────────────────────────────
    op.create_table(
        "job_descriptions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_job_descriptions"),
    )

    # ── job_requirements ──────────────────────────────────────────────────────
    op.create_table(
        "job_requirements",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("job_description_id", sa.String(36), nullable=False),
        sa.Column("requirement_text", sa.Text(), nullable=False),
        sa.Column(
            "requirement_type",
            sa.String(20),
            nullable=False,
        ),
        sa.Column(
            "importance",
            sa.String(10),
            nullable=False,
            server_default="required",
        ),
        sa.Column(
            "extraction_type",
            sa.String(10),
            nullable=False,
        ),
        sa.Column("normalized_skills", sa.JSON(), nullable=False,
                  server_default="[]"),
        sa.Column("source_span", sa.JSON(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("id", name="pk_job_requirements"),
        sa.ForeignKeyConstraint(
            ["job_description_id"], ["job_descriptions.id"],
            name="fk_job_requirements_job_description",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_job_requirements_job_description_id",
                    "job_requirements", ["job_description_id"])

    # ── resume_versions ───────────────────────────────────────────────────────
    op.create_table(
        "resume_versions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("original_resume_id", sa.String(36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("ats_score", sa.Float(), nullable=True),
        sa.Column(
            "decision",
            sa.String(4),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_resume_versions"),
        sa.UniqueConstraint(
            "original_resume_id", "version_number",
            name="uq_resume_versions_resume_version",
        ),
        sa.ForeignKeyConstraint(
            ["original_resume_id"], ["resume_documents.id"],
            name="fk_resume_versions_resume_document",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_resume_versions_original_resume_id",
                    "resume_versions", ["original_resume_id"])

    # ── proposed_edits ────────────────────────────────────────────────────────
    op.create_table(
        "proposed_edits",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("resume_version_id", sa.String(36), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("proposed_text", sa.Text(), nullable=False),
        sa.Column(
            "edit_type",
            sa.String(30),
            nullable=False,
        ),
        sa.Column(
            "verification_status",
            sa.String(30),
            nullable=False,
            server_default="Needs Confirmation",
        ),
        sa.Column("edit_cost", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("score_contribution", sa.Float(), nullable=False,
                  server_default="0.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_proposed_edits"),
        sa.ForeignKeyConstraint(
            ["resume_version_id"], ["resume_versions.id"],
            name="fk_proposed_edits_resume_version",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_proposed_edits_resume_version_id",
                    "proposed_edits", ["resume_version_id"])

    # ── proposed_edit_facts (junction) ────────────────────────────────────────
    op.create_table(
        "proposed_edit_facts",
        sa.Column("proposed_edit_id", sa.String(36), nullable=False),
        sa.Column("candidate_fact_id", sa.String(36), nullable=False),
        sa.PrimaryKeyConstraint("proposed_edit_id", "candidate_fact_id",
                                name="pk_proposed_edit_facts"),
        sa.ForeignKeyConstraint(
            ["proposed_edit_id"], ["proposed_edits.id"],
            name="fk_pef_proposed_edit", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_fact_id"], ["candidate_facts.id"],
            name="fk_pef_candidate_fact", ondelete="CASCADE",
        ),
    )

    # ── proposed_edit_requirements (junction) ─────────────────────────────────
    op.create_table(
        "proposed_edit_requirements",
        sa.Column("proposed_edit_id", sa.String(36), nullable=False),
        sa.Column("job_requirement_id", sa.String(36), nullable=False),
        sa.PrimaryKeyConstraint("proposed_edit_id", "job_requirement_id",
                                name="pk_proposed_edit_requirements"),
        sa.ForeignKeyConstraint(
            ["proposed_edit_id"], ["proposed_edits.id"],
            name="fk_per_proposed_edit", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_requirement_id"], ["job_requirements.id"],
            name="fk_per_job_requirement", ondelete="CASCADE",
        ),
    )

    # ── experiment_runs ───────────────────────────────────────────────────────
    op.create_table(
        "experiment_runs",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("resume_id", sa.String(36), nullable=False),
        sa.Column("job_description_id", sa.String(36), nullable=False),
        sa.Column("model_configuration", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "baseline_method",
            sa.String(20),
            nullable=False,
        ),
        sa.Column("original_score", sa.Float(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("decision_flipped", sa.Boolean(), nullable=False),
        sa.Column("total_edit_cost", sa.Float(), nullable=False),
        sa.Column("grounding_metrics", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("random_seed", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id", name="pk_experiment_runs"),
        sa.ForeignKeyConstraint(
            ["resume_id"], ["resume_documents.id"],
            name="fk_experiment_runs_resume",
        ),
        sa.ForeignKeyConstraint(
            ["job_description_id"], ["job_descriptions.id"],
            name="fk_experiment_runs_job_description",
        ),
    )

    # ── experiment_run_edits (junction) ───────────────────────────────────────
    op.create_table(
        "experiment_run_edits",
        sa.Column("experiment_run_id", sa.String(36), nullable=False),
        sa.Column("proposed_edit_id", sa.String(36), nullable=False),
        sa.PrimaryKeyConstraint("experiment_run_id", "proposed_edit_id",
                                name="pk_experiment_run_edits"),
        sa.ForeignKeyConstraint(
            ["experiment_run_id"], ["experiment_runs.id"],
            name="fk_ere_experiment_run", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposed_edit_id"], ["proposed_edits.id"],
            name="fk_ere_proposed_edit", ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("experiment_run_edits")
    op.drop_table("experiment_runs")
    op.drop_table("proposed_edit_requirements")
    op.drop_table("proposed_edit_facts")
    op.drop_table("proposed_edits")
    op.drop_table("resume_versions")
    op.drop_table("job_requirements")
    op.drop_table("job_descriptions")
    op.drop_table("candidate_facts")
    op.drop_table("resume_documents")
