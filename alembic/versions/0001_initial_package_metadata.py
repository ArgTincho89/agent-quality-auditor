"""Create metadata-only package and artifact-reference tables."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_packages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("package_id", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=255), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=True),
        sa.Column("extra_fields", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "package_id", "version", name="uq_agent_packages_identity_version"
        ),
    )
    op.create_index("ix_agent_packages_package_id", "agent_packages", ["package_id"])
    op.create_table(
        "artifact_metadata",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("package_record_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=2048), nullable=False),
        sa.Column("kind", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=255), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("extra_fields", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["package_record_id"], ["agent_packages.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("package_record_id", "position", name="uq_artifact_package_position"),
    )
    op.create_index(
        "ix_artifact_metadata_package_record_id", "artifact_metadata", ["package_record_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_artifact_metadata_package_record_id", table_name="artifact_metadata")
    op.drop_table("artifact_metadata")
    op.drop_index("ix_agent_packages_package_id", table_name="agent_packages")
    op.drop_table("agent_packages")
