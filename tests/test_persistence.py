import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from aqa_core.contracts import AgentPackage
from aqa_core.persistence import (
    AgentPackageRecord,
    Base,
    DuplicatePackageVersionError,
    PackageRepository,
)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


def build_package(package_id: str, version: str) -> AgentPackage:
    return AgentPackage.model_validate(
        {
            "package_id": package_id,
            "version": version,
            "manifest": {"domain": "example", "vendor_manifest": {"edition": 3}},
            "artifacts": [
                {
                    "path": "instructions/first.md",
                    "kind": "skill",
                    "media_type": "text/markdown",
                    "metadata": {"language": "en"},
                    "vendor_artifact": {"rank": 1},
                },
                {
                    "path": "tools/schema.json",
                    "kind": "tool_spec",
                    "metadata": {"format": "json-schema"},
                },
            ],
            "vendor_package": {"retention": "short"},
        }
    )


def test_package_insert_read_and_list_preserve_metadata_and_order(session: Session) -> None:
    repository = PackageRepository(session)
    package = build_package("agent-zeta", "1.0.0")
    repository.add(package)
    repository.add(build_package("agent-alpha", "2.0.0"))
    repository.add(build_package("agent-zeta", "2.0.0"))
    session.commit()

    loaded = repository.get("agent-zeta", "1.0.0")
    assert loaded is not None
    assert loaded.model_dump(mode="json") == package.model_dump(mode="json")
    assert loaded.artifacts[0].path == "instructions/first.md"
    assert loaded.artifacts[1].path == "tools/schema.json"
    assert loaded.manifest is not None
    assert loaded.manifest.model_extra["vendor_manifest"] == {"edition": 3}
    assert loaded.model_extra["vendor_package"] == {"retention": "short"}
    assert loaded.artifacts[0].model_extra["vendor_artifact"] == {"rank": 1}
    record = session.scalar(
        select(AgentPackageRecord).where(
            AgentPackageRecord.package_id == "agent-zeta",
            AgentPackageRecord.version == "1.0.0",
        )
    )
    assert record is not None
    assert record.created_at is not None
    assert record.updated_at is not None
    assert repository.get("missing", "1") is None

    listed = repository.list()
    assert [(item.package_id, item.version) for item in listed] == [
        ("agent-alpha", "2.0.0"),
        ("agent-zeta", "1.0.0"),
        ("agent-zeta", "2.0.0"),
    ]


def test_duplicate_package_version_is_rejected_but_new_version_is_allowed(
    session: Session,
) -> None:
    repository = PackageRepository(session)
    repository.add(build_package("versioned-agent", "1.0"))
    session.flush()

    with pytest.raises(
        DuplicatePackageVersionError,
        match="versioned-agent@1.0",
    ):
        repository.add(build_package("versioned-agent", "1.0"))

    repository.add(build_package("versioned-agent", "1.1"))
    repository.add(
        AgentPackage.model_validate(
            {
                "package_id": "manifestless-agent",
                "version": "1",
                "artifacts": [],
            }
        )
    )
    session.commit()
    assert [(package.package_id, package.version) for package in repository.list()] == [
        ("manifestless-agent", "1"),
        ("versioned-agent", "1.0"),
        ("versioned-agent", "1.1"),
    ]
    assert repository.get("manifestless-agent", "1").manifest is None
