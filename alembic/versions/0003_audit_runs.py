"""Persist completed static audit-run results."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_audit_runs"
down_revision: Union[str, None] = "0002_artifact_fingerprints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_runs",
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("package_id", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=255), nullable=False),
        sa.Column("overall_state", sa.String(length=32), nullable=False),
        sa.Column("overall_outcome", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("results_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_audit_runs_package_id", "audit_runs", ["package_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_runs_package_id", table_name="audit_runs")
    op.drop_table("audit_runs")
