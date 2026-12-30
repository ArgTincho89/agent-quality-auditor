"""Persist local artifact blob references and package fingerprints."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_artifact_fingerprints"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agent_packages", sa.Column("package_fingerprint", sa.String(length=64), nullable=True))
    op.add_column("artifact_metadata", sa.Column("sha256", sa.String(length=64), nullable=True))
    op.add_column("artifact_metadata", sa.Column("size_bytes", sa.Integer(), nullable=True))
    op.add_column("artifact_metadata", sa.Column("storage_key", sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column("artifact_metadata", "storage_key")
    op.drop_column("artifact_metadata", "size_bytes")
    op.drop_column("artifact_metadata", "sha256")
    op.drop_column("agent_packages", "package_fingerprint")
