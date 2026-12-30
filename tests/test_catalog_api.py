import asyncio
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from aqa_api.main import app, get_database_session
from aqa_core.persistence import Base


API_TOKEN = "test-only-catalog-token"


@pytest.fixture
def catalog_database() -> Iterator[None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_database_session() -> Iterator[Session]:
        with Session(engine) as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_database_session] = override_database_session
    yield
    app.dependency_overrides.pop(get_database_session, None)
    engine.dispose()


def request(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    json: dict[str, object] | None = None,
) -> httpx.Response:
    async def send_request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.request(method, path, headers=headers, json=json)

    return asyncio.run(send_request())


def package_payload(package_id: str, version: str) -> dict[str, object]:
    return {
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
                "media_type": None,
                "metadata": {},
            },
        ],
        "vendor_package": {"retention": "short"},
    }


def authorized_headers() -> dict[str, str]:
    return {"X-AQA-API-Key": API_TOKEN}


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/packages", None),
        ("POST", "/packages", package_payload("unauthorized", "1")),
        ("GET", "/packages/sample/versions", None),
        ("GET", "/packages/sample/versions/1", None),
    ],
)
@pytest.mark.parametrize(
    ("configured_token", "headers", "expected_status"),
    [
        (API_TOKEN, None, 401),
        (API_TOKEN, {"X-AQA-API-Key": "invalid-token"}, 401),
        (None, {"X-AQA-API-Key": API_TOKEN}, 503),
    ],
)
def test_catalog_routes_fail_closed_without_valid_server_and_client_tokens(
    catalog_database: None,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    payload: dict[str, object] | None,
    configured_token: str | None,
    headers: dict[str, str] | None,
    expected_status: int,
) -> None:
    if configured_token is None:
        monkeypatch.delenv("AQA_API_TOKEN", raising=False)
    else:
        monkeypatch.setenv("AQA_API_TOKEN", configured_token)

    response = request(method, path, headers=headers, json=payload)

    assert response.status_code == expected_status
    assert "test-only-catalog-token" not in response.text


def test_health_remains_unauthenticated_when_catalog_token_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AQA_API_TOKEN", raising=False)

    response = request("GET", "/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_duplicate_and_read_package_metadata(
    catalog_database: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)
    payload = package_payload("catalog-agent", "1.0")

    created = request("POST", "/packages", headers=authorized_headers(), json=payload)
    duplicate = request("POST", "/packages", headers=authorized_headers(), json=payload)
    loaded = request(
        "GET",
        "/packages/catalog-agent/versions/1.0",
        headers=authorized_headers(),
    )

    assert created.status_code == 201
    assert created.json() == payload
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Package version already exists."}
    assert loaded.status_code == 200
    assert loaded.json() == payload
    assert loaded.json()["artifacts"][0]["path"] == "instructions/first.md"
    assert loaded.json()["artifacts"][1]["path"] == "tools/schema.json"


def test_package_pagination_and_version_listing_are_deterministic(
    catalog_database: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)
    for package_id, version in (
        ("agent-zeta", "1.0"),
        ("agent-alpha", "2.0"),
        ("agent-alpha", "1.0"),
    ):
        response = request(
            "POST",
            "/packages",
            headers=authorized_headers(),
            json=package_payload(package_id, version),
        )
        assert response.status_code == 201

    first_page = request("GET", "/packages?limit=2", headers=authorized_headers())
    second_page = request(
        "GET", "/packages?limit=2&offset=2", headers=authorized_headers()
    )
    versions = request(
        "GET", "/packages/agent-alpha/versions", headers=authorized_headers()
    )

    assert [(item["package_id"], item["version"]) for item in first_page.json()] == [
        ("agent-alpha", "1.0"),
        ("agent-alpha", "2.0"),
    ]
    assert [(item["package_id"], item["version"]) for item in second_page.json()] == [
        ("agent-zeta", "1.0")
    ]
    assert versions.status_code == 200
    assert versions.json() == ["1.0", "2.0"]


def test_pagination_rejects_out_of_bounds_values(
    catalog_database: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)

    too_many = request("GET", "/packages?limit=101", headers=authorized_headers())
    negative_offset = request(
        "GET", "/packages?offset=-1", headers=authorized_headers()
    )

    assert too_many.status_code == 422
    assert negative_offset.status_code == 422


@pytest.mark.parametrize(
    ("path", "expected_detail"),
    [
        ("/packages/missing/versions", "Package not found."),
        ("/packages/missing/versions/1.0", "Package version not found."),
    ],
)
def test_unknown_package_and_version_return_stable_not_found_responses(
    catalog_database: None,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    expected_detail: str,
) -> None:
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)

    response = request("GET", path, headers=authorized_headers())

    assert response.status_code == 404
    assert response.json() == {"detail": expected_detail}
