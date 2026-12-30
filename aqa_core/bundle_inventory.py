"""Derive an artifact inventory from uploaded file paths, without reading content."""

from pathlib import PurePosixPath

from aqa_core.contracts import ArtifactMetadata


MEDIA_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".json": "application/json",
    ".txt": "text/plain",
}
CONFIG_SUFFIXES = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg"}


def infer_artifact(path: str) -> ArtifactMetadata:
    """Classify one canonical archive path by naming convention only."""
    pure = PurePosixPath(path)
    name = pure.name.lower()
    suffix = pure.suffix.lower()
    folders = {part.lower() for part in pure.parts[:-1]}
    if name.endswith(".agent.yaml") or (
        len(pure.parts) == 1 and name in {"agent.yaml", "agent.yml"}
    ):
        kind = "agent_manifest"
    elif name == "skill.md":
        kind = "skill"
    elif suffix in {".md", ".markdown"}:
        kind = "prompt" if folders & {"prompts", "instructions"} else "documentation"
    elif suffix == ".json" and "tools" in folders:
        kind = "tool_schema"
    elif suffix in CONFIG_SUFFIXES:
        kind = "configuration"
    else:
        kind = "file"
    return ArtifactMetadata(path=path, kind=kind, media_type=MEDIA_TYPES.get(suffix))
