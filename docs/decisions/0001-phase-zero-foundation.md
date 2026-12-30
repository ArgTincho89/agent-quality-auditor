# Decision 0001: Phase 0 local foundation

**Status:** Accepted for the local foundation only · **Date:** 2026-12-30

This decision records the implemented Phase 0 baseline. It does not declare the AQA audit product complete.

## Implemented decisions

| Area | Decision and status |
|---|---|
| API | Python and FastAPI provide the initial ASGI API. |
| Contracts | Pydantic package and manifest contracts preserve unknown fields and support extensible artifact kinds. |
| Persistence | SQLAlchemy models and explicit Alembic migrations manage metadata. PostgreSQL is the intended production database, but has not been tested; SQLite is the test and demo backend. |
| Catalog lifecycle | Package metadata and artifact inventory are registered before ingest. Ingested bytes are stored outside the database. |
| Ingestion | ZIP is the provisional v1 transport. Path, size, entry-count, and compression-ratio checks apply. Artifact bytes remain opaque and are never parsed or executed during ingestion. |
| Integrity and storage | Blobs use content-addressed SHA-256 keys. A deterministic SHA-256 package fingerprint is computed from normalized artifact paths, hashes, and sizes. |
| Authentication | `AQA_API_TOKEN` and `X-AQA-API-Key` implement a single shared local development key. This is not production authentication and does not authorize network exposure. |
| Automation | Local checks and an isolated acceptance demo are available. No CI provider workflow has been adopted or configured. |

## Verification and limits

`py scripts/demo.py` applies migrations from `base` to `head` in a temporary SQLite database and exercises registration, ZIP upload, retrieval, and independent artifact/fingerprint checks for two synthetic multi-artifact packages. The run has no external service or default database/blob-store side effects.

The Phase 0 acceptance does not include PostgreSQL verification, malware/secret/PII scanning, agent evaluation, workers, or a user-facing audit UI. The later Phase 1.1 static package preflight does not execute an agent or provide live progress. Blob orphan cleanup after a later database failure, production authentication, and deployment controls remain open. The local Phase 0 demo proves package catalog and safe ingestion only.

## Next milestone

The Phase 1.1 static package preflight is recorded in [Decision 0002](0002-static-package-preflight.md). The next recommended slice is an adapter contract and first safe execution mode; later work should add visible progress and linked results without implying universal agent support.
