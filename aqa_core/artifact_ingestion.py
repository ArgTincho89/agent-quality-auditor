"""Safe, opaque ZIP ingestion and content-addressed local blob storage."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import tempfile
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


MIB = 1024 * 1024


class IngestionError(ValueError):
    """An archive or inventory violates the safe-ingestion contract."""


class IngestionLimitError(IngestionError):
    """An archive exceeds a configured ingestion limit."""


@dataclass(frozen=True)
class IngestionLimits:
    max_artifact_bytes: int = 50 * MIB
    max_package_bytes: int = 250 * MIB
    max_compressed_bytes: int = 100 * MIB
    max_entries: int = 1000
    max_compression_ratio: int = 1000

    @classmethod
    def from_environment(cls) -> "IngestionLimits":
        defaults = cls()
        settings = {
            "AQA_MAX_ARTIFACT_BYTES": (defaults.max_artifact_bytes, 1024**3),
            "AQA_MAX_PACKAGE_BYTES": (defaults.max_package_bytes, 2 * 1024**3),
            "AQA_MAX_COMPRESSED_BYTES": (defaults.max_compressed_bytes, 1024**3),
            "AQA_MAX_ARTIFACT_COUNT": (defaults.max_entries, 10_000),
            "AQA_MAX_COMPRESSION_RATIO": (defaults.max_compression_ratio, 10_000),
        }
        values: dict[str, int] = {}
        for name, (default, ceiling) in settings.items():
            raw = os.environ.get(name)
            try:
                value = default if raw is None else int(raw)
            except ValueError as error:
                raise IngestionError("Ingestion limit configuration is invalid.") from error
            if value < 1 or value > ceiling:
                raise IngestionError("Ingestion limit configuration is invalid.")
            values[name] = value
        return cls(
            max_artifact_bytes=values["AQA_MAX_ARTIFACT_BYTES"],
            max_package_bytes=values["AQA_MAX_PACKAGE_BYTES"],
            max_compressed_bytes=values["AQA_MAX_COMPRESSED_BYTES"],
            max_entries=values["AQA_MAX_ARTIFACT_COUNT"],
            max_compression_ratio=values["AQA_MAX_COMPRESSION_RATIO"],
        )


@dataclass(frozen=True)
class StoredArtifact:
    path: str
    sha256: str
    size_bytes: int
    storage_key: str


def canonical_archive_path(value: str, *, directory: bool = False) -> str:
    """Validate and return a portable relative POSIX-style artifact path."""
    if not value or "\\" in value or "\x00" in value or len(value) > 2048:
        raise IngestionError("Archive contains an unsafe path.")
    if any(ord(character) < 32 or 127 <= ord(character) <= 159 for character in value):
        raise IngestionError("Archive contains an unsafe path.")
    path = value[:-1] if directory and value.endswith("/") else value
    if not path or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise IngestionError("Archive contains an unsafe path.")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise IngestionError("Archive contains an unsafe path.")
    if any(":" in part or part.endswith((".", " ")) for part in parts):
        raise IngestionError("Archive contains a non-portable path.")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if any(part.split(".", 1)[0].upper() in reserved for part in parts):
        raise IngestionError("Archive contains a non-portable path.")
    return unicodedata.normalize("NFC", path)


def fingerprint_artifacts(artifacts: list[StoredArtifact]) -> str:
    """Hash compact UTF-8 JSON rows [path, sha256, size], sorted by path."""
    rows = [
        [item.path, item.sha256, item.size_bytes]
        for item in sorted(artifacts, key=lambda item: item.path)
    ]
    canonical = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def archive_file_paths(archive: BinaryIO, limits: IngestionLimits) -> list[str]:
    """List canonical file paths from the ZIP directory; ingest_zip re-validates entries."""
    try:
        with zipfile.ZipFile(archive, mode="r") as zipped:
            members = zipped.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, struct.error, OverflowError) as error:
        raise IngestionError("Request body is not a valid ZIP archive.") from error
    if len(members) > limits.max_entries:
        raise IngestionLimitError("Archive exceeds the artifact count limit.")
    archive.seek(0)
    return [
        canonical_archive_path(info.orig_filename)
        for info in members
        if not info.orig_filename.endswith("/")
    ]


def ingest_zip(
    archive: BinaryIO,
    inventory_paths: list[str],
    storage_root: Path,
    limits: IngestionLimits,
) -> tuple[list[StoredArtifact], str]:
    """Read archive members as opaque bytes; never extract archive paths."""
    expected: dict[str, str] = {}
    for path in inventory_paths:
        canonical = canonical_archive_path(path)
        key = canonical.casefold()
        if key in expected:
            raise IngestionError("Artifact inventory contains duplicate paths.")
        expected[key] = canonical
    if not expected:
        raise IngestionError("Package artifact inventory must not be empty.")

    storage_root.mkdir(parents=True, exist_ok=True)
    staging_root = storage_root / ".staging"
    staging_root.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[StoredArtifact, Path]] = []
    seen: dict[str, str] = {}
    total_uncompressed = 0
    file_count = 0
    try:
        try:
            zipped = zipfile.ZipFile(archive, mode="r")
        except (zipfile.BadZipFile, OSError, ValueError, struct.error, OverflowError) as error:
            raise IngestionError("Request body is not a valid ZIP archive.") from error
        with zipped:
            try:
                members = zipped.infolist()
            except (zipfile.BadZipFile, OSError, ValueError, struct.error, OverflowError) as error:
                raise IngestionError("Request body is not a valid ZIP archive.") from error
            if len(members) > limits.max_entries:
                raise IngestionLimitError("Archive exceeds the artifact count limit.")
            for info in members:
                is_directory = info.orig_filename.endswith("/")
                canonical = canonical_archive_path(info.orig_filename, directory=is_directory)
                key = canonical.casefold()
                if key in seen:
                    raise IngestionError("Archive contains duplicate or case-colliding paths.")
                seen[key] = canonical
                mode = (info.external_attr >> 16) & 0xFFFF
                file_type = stat.S_IFMT(mode)
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR) or (
                    file_type == stat.S_IFDIR and not is_directory
                ) or (file_type == stat.S_IFREG and is_directory):
                    raise IngestionError("Archive contains a special file entry.")
                if info.flag_bits & 0x1:
                    raise IngestionError("Encrypted ZIP entries are not accepted.")
                if is_directory:
                    if info.file_size != 0 or info.compress_size != 0:
                        raise IngestionError("ZIP directory entries must not contain data.")
                    continue
                file_count += 1
                if file_count > limits.max_entries:
                    raise IngestionLimitError("Archive exceeds the artifact count limit.")
                if key not in expected or expected[key] != canonical:
                    raise IngestionError("Archive entries do not match the package inventory.")
                if info.file_size < 0 or info.file_size > limits.max_artifact_bytes:
                    raise IngestionLimitError("Archive entry exceeds the artifact size limit.")
                total_uncompressed += info.file_size
                if total_uncompressed > limits.max_package_bytes:
                    raise IngestionLimitError("Archive exceeds the package size limit.")
                if info.file_size and info.file_size > max(1, info.compress_size) * limits.max_compression_ratio:
                    raise IngestionLimitError("Archive entry exceeds the compression ratio limit.")

            if file_count == 0:
                raise IngestionError("ZIP archive must contain at least one file.")
            if file_count != len(expected):
                raise IngestionError("Archive entries do not match the package inventory.")

            actual_total = 0
            for info in members:
                if info.orig_filename.endswith("/"):
                    continue
                canonical = canonical_archive_path(info.orig_filename)
                digest = hashlib.sha256()
                actual_size = 0
                descriptor, staging_name = tempfile.mkstemp(prefix="blob-", dir=staging_root)
                staging_path = Path(staging_name)
                try:
                    with os.fdopen(descriptor, "wb") as staged_file, zipped.open(info, "r") as source:
                        while chunk := source.read(64 * 1024):
                            actual_size += len(chunk)
                            actual_total += len(chunk)
                            if actual_size > limits.max_artifact_bytes:
                                raise IngestionLimitError("Archive entry exceeds the artifact size limit.")
                            if actual_total > limits.max_package_bytes:
                                raise IngestionLimitError("Archive exceeds the package size limit.")
                            digest.update(chunk)
                            staged_file.write(chunk)
                    if actual_size != info.file_size:
                        raise IngestionError("ZIP entry size does not match its header.")
                except IngestionError:
                    staging_path.unlink(missing_ok=True)
                    raise
                except (
                    RuntimeError,
                    NotImplementedError,
                    OSError,
                    EOFError,
                    ValueError,
                    OverflowError,
                    zlib.error,
                    zipfile.BadZipFile,
                    struct.error,
                ) as error:
                    staging_path.unlink(missing_ok=True)
                    raise IngestionError("ZIP archive contains an unreadable entry.") from error
                except Exception:
                    staging_path.unlink(missing_ok=True)
                    raise
                sha256 = digest.hexdigest()
                artifact = StoredArtifact(
                    path=canonical,
                    sha256=sha256,
                    size_bytes=actual_size,
                    storage_key=f"sha256/{sha256[:2]}/{sha256}",
                )
                staged.append((artifact, staging_path))

        for artifact, staging_path in staged:
            target = storage_root / "sha256" / artifact.sha256[:2] / artifact.sha256
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.stat().st_size == artifact.size_bytes:
                existing_hash = hashlib.sha256()
                with target.open("rb") as existing:
                    while chunk := existing.read(64 * 1024):
                        existing_hash.update(chunk)
                if existing_hash.hexdigest() == artifact.sha256:
                    staging_path.unlink(missing_ok=True)
                    continue
            os.replace(staging_path, target)
        artifacts = [item for item, _ in staged]
        return artifacts, fingerprint_artifacts(artifacts)
    finally:
        for _, staging_path in staged:
            staging_path.unlink(missing_ok=True)
        try:
            staging_root.rmdir()
        except OSError:
            pass


def default_storage_root() -> Path:
    """Return the configured local blob root, outside the database."""
    configured = os.environ.get("AQA_ARTIFACT_DIR")
    return Path(configured).expanduser() if configured and configured.strip() else Path("data/artifacts")
