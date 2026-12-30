# Agent Quality Auditor

## Current foundation

The API exposes an unauthenticated `GET /health` and shared-key-protected catalog endpoints. The Phase 0.6 slice adds opaque ZIP artifact ingestion at `POST /packages/{package_id}/versions/{version}/artifacts`. Agent evaluation, pipeline runtime, and UI remain unimplemented. See [PLAN_DESARROLLO_AQA.md](PLAN_DESARROLLO_AQA.md) for phase status and limits.

Requires Python 3.12 or newer. `requirements.txt` pins the direct project dependencies; it is not a complete transitive lock file.

## Install

```powershell
py -m pip install -r requirements.txt
```

## Run the API

```powershell
py -m uvicorn aqa_api.main:app --reload
```

The health endpoint is available at `http://127.0.0.1:8000/health`.

Catalog requests require an `X-AQA-API-Key` header matching `AQA_API_TOKEN`. Configure the token through a secure local environment mechanism outside the repository; never commit, log, or paste its value into project files. If the server token is unset, catalog endpoints return `503`; missing or invalid request keys return `401`.

This is a provisional shared local development key, not user identity, tenant isolation, RBAC, or production authentication. Keep the service bound to localhost and do not expose it over a network.

## Database and migrations

`DATABASE_URL` selects the database. The default is the local SQLite file `sqlite:///./aqa.db`; PostgreSQL is the intended production database. Schema changes are applied explicitly, never at API import or startup:

```powershell
py -m alembic upgrade head
```

Use `py -m alembic downgrade -1` to revert the latest migration. Package metadata and SHA-256/size/storage-key references are persisted in SQLite-compatible SQLAlchemy tables; artifact bytes are stored locally outside the database. PostgreSQL is not verified.

## Safe artifact ingestion (provisional v1)

Register a package version and its complete artifact path inventory with `POST /packages` before uploading its bytes. Send the raw ZIP body (not multipart) to `POST /packages/{package_id}/versions/{version}/artifacts` with `Content-Type: application/zip` and the same `X-AQA-API-Key` header. The response includes each artifact's SHA-256, byte size, content-addressed storage key, and the package fingerprint. Repeating identical bytes is idempotent; different bytes for an already ingested version return `409`.

The transport choice is provisional: files may use arbitrary extensions and are retained as opaque bytes. The ZIP file list must exactly match the registered inventory. Ingestion does not parse, inspect, evaluate, import, or execute artifact contents.

| Limit | Default | Environment variable |
|---|---:|---|
| Compressed request body | 100 MiB | `AQA_MAX_COMPRESSED_BYTES` |
| One artifact | 50 MiB | `AQA_MAX_ARTIFACT_BYTES` |
| Total uncompressed package | 250 MiB | `AQA_MAX_PACKAGE_BYTES` |
| Artifact count | 1,000 | `AQA_MAX_ARTIFACT_COUNT` |
| Compression ratio | 1,000:1 | `AQA_MAX_COMPRESSION_RATIO` |

Limits must be positive integers within implementation ceilings. Blob files use `sha256/<first-two-hex>/<full-sha256>` keys under `AQA_ARTIFACT_DIR` (default `data/artifacts/`); archive paths are never used as filesystem paths. Keep any custom storage directory outside the repository or Git-ignored. The archive is streamed into a size-capped temporary file. Database writes happen only after blob storage succeeds. If the database transaction subsequently fails, unreferenced content-addressed blobs may remain as harmless orphans; no database row points to an unstored blob. Local databases, default artifact data, temporary files, environment files, and Python caches are ignored by Git.

## Run local checks

Run the test suite and Python syntax compilation from the project root:

```powershell
py scripts/checks.py
```

The same script can be run with `python scripts/checks.py` where `py` is not available. Tests use HTTPX's in-process ASGI transport and do not require a running server. No CI workflow is configured; the provider-specific workflow remains undecided.

## Run the Phase 0 acceptance demo

From the project root, run:

```powershell
py scripts/demo.py
```

The demo explicitly migrates an isolated temporary SQLite database from `base` to `head`, then registers, uploads, and retrieves synthetic software-development and dental-clinic-secretary bundles through the API in-process. It prints each package ID/version, artifact count, verified fingerprint, and success result; it never prints artifact contents or the ephemeral API token. A nonzero exit indicates a migration, API, artifact, or hash verification failure.

The temporary database, blob directory, and high-entropy API token are isolated for the run; environment values are restored and temporary files are removed on success or failure. Work stays under the Git-ignored project `data/` directory. The demo binds no port, starts no external service, and does not access the default database or blob store. Artifacts remain opaque and are not evaluated or executed.

This acceptance covers only the local Phase 0 foundation. It does not mean AQA's audit product is complete: no agent evaluation, audit pipeline, or user-facing UI is implemented. Malware, secret, and PII scanning are also not implemented. See the [Phase 0 decision report](docs/decisions/0001-phase-zero-foundation.md) and [roadmap](PLAN_DESARROLLO_AQA.md) for accepted decisions and limitations.

Latest local verification and the PostgreSQL integration status are recorded in [PLAN_DESARROLLO_AQA.md](PLAN_DESARROLLO_AQA.md).

Next recommended milestone: **Phase 1 MVP audit vertical slice**, starting by defining profiling, planning, execution, and reporting pipeline boundaries. This work is planned, not implemented. The ZIP transport, path safety rules, and limit defaults remain provisional v1 decisions. Catalog and ingestion operations use only the provisional local shared key. Keep the service bound to localhost and do not expose it over a network.
