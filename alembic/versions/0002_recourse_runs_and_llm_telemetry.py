"""Add persistent recourse_runs isolation and LLM telemetry columns.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recourse_runs",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("resume_version_id", sa.String(36), nullable=False),
        sa.Column("original_resume_id", sa.String(36), nullable=False),
        sa.Column("job_description_id", sa.String(36), nullable=False),
        sa.Column("ats_config", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("optimization_config", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="feasible"),
        sa.Column("baseline_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("projected_score", sa.Float(), nullable=True),
        sa.Column("total_edit_cost", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("constraints_violated", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("verification_reports", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("accepted_version_id", sa.String(36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_recourse_runs"),
        sa.ForeignKeyConstraint(
            ["resume_version_id"],
            ["resume_versions.id"],
            name="fk_recourse_runs_resume_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["original_resume_id"],
            ["resume_documents.id"],
            name="fk_recourse_runs_original_resume",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_description_id"],
            ["job_descriptions.id"],
            name="fk_recourse_runs_job_description",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["accepted_version_id"],
            ["resume_versions.id"],
            name="fk_recourse_runs_accepted_version",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_recourse_runs_resume_version_id", "recourse_runs", ["resume_version_id"])
    op.create_index(
        "ix_recourse_runs_original_resume_id", "recourse_runs", ["original_resume_id"]
    )
    op.create_index(
        "ix_recourse_runs_job_description_id", "recourse_runs", ["job_description_id"]
    )

    with op.batch_alter_table("proposed_edits") as batch_op:
        batch_op.add_column(sa.Column("recourse_run_id", sa.String(36), nullable=True))
        batch_op.create_index("ix_proposed_edits_recourse_run_id", ["recourse_run_id"])
        batch_op.create_foreign_key(
            "fk_proposed_edits_recourse_run",
            "recourse_runs",
            ["recourse_run_id"],
            ["id"],
            ondelete="CASCADE",
        )

    with op.batch_alter_table("experiment_runs") as batch_op:
        batch_op.add_column(sa.Column("token_usage", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("estimated_cost_usd", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("duration_ms", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default="completed",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("experiment_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("duration_ms")
        batch_op.drop_column("estimated_cost_usd")
        batch_op.drop_column("token_usage")

    with op.batch_alter_table("proposed_edits") as batch_op:
        batch_op.drop_constraint("fk_proposed_edits_recourse_run", type_="foreignkey")
        batch_op.drop_index("ix_proposed_edits_recourse_run_id")
        batch_op.drop_column("recourse_run_id")

    op.drop_index("ix_recourse_runs_job_description_id", table_name="recourse_runs")
    op.drop_index("ix_recourse_runs_original_resume_id", table_name="recourse_runs")
    op.drop_index("ix_recourse_runs_resume_version_id", table_name="recourse_runs")
    op.drop_table("recourse_runs")

