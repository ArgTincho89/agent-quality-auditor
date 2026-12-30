from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_migrations_upgrade_rollback_and_reupgrade_preserve_existing_records(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    database_path = tmp_path / "migration-test.sqlite"
    database_url = URL.create("sqlite", database=str(database_path)).render_as_string(
        hide_password=False
    )
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    engine = create_engine(database_url)

    assert inspect(engine).get_table_names() == []

    command.upgrade(config, "0001_initial")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO agent_packages "
                "(package_id, version, manifest, extra_fields) "
                "VALUES ('legacy-agent', '1.0', NULL, '{}')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO artifact_metadata "
                "(package_record_id, position, path, kind, metadata, extra_fields) "
                "VALUES (1, 0, 'prompt.md', 'prompt', '{}', '{}')"
            )
        )

    command.upgrade(config, "head")
    assert set(inspect(engine).get_table_names()) >= {
        "agent_packages",
        "artifact_metadata",
        "audit_runs",
        "alembic_version",
    }
    assert {"package_fingerprint"}.issubset(
        {column["name"] for column in inspect(engine).get_columns("agent_packages")}
    )
    assert {"sha256", "size_bytes", "storage_key"}.issubset(
        {column["name"] for column in inspect(engine).get_columns("artifact_metadata")}
    )
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT package_id FROM agent_packages")) == "legacy-agent"
        assert connection.scalar(text("SELECT path FROM artifact_metadata")) == "prompt.md"
        assert connection.scalar(text("SELECT package_fingerprint FROM agent_packages")) is None
        assert connection.scalar(text("SELECT sha256 FROM artifact_metadata")) is None

    command.downgrade(config, "0001_initial")
    assert "audit_runs" not in inspect(engine).get_table_names()
    assert "package_fingerprint" not in {
        column["name"] for column in inspect(engine).get_columns("agent_packages")
    }
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT package_id FROM agent_packages")) == "legacy-agent"

    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT path FROM artifact_metadata")) == "prompt.md"
        assert connection.scalar(text("SELECT storage_key FROM artifact_metadata")) is None

    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
