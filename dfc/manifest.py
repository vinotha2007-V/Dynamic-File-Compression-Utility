"""Compression manifest (.dfc.json) creation, storage, and loading."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dfc.errors import ManifestError

MANIFEST_SUFFIX = ".dfc.json"
MANIFEST_VERSION = 1


@dataclass
class Manifest:
    """Metadata recorded alongside every compressed output."""

    version: int = MANIFEST_VERSION
    codec: str = ""
    level: int = 0
    mode: str = ""
    original_name: str = ""
    original_size: int = 0
    compressed_size: int = 0
    compression_ratio: float = 0.0
    original_sha256: str = ""
    compressed_sha256: str = ""
    dictionary_sha256: Optional[str] = None
    dictionary_size: Optional[int] = None
    parallel_workers: int = 1
    parallel_frames: int = 0
    created_utc: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Manifest":
        known = {f for f in cls.__dataclass_fields__}
        extra = {k: v for k, v in data.items() if k not in known}
        kwargs = {k: v for k, v in data.items() if k in known}
        kwargs.setdefault("extra", extra)
        return cls(**kwargs)


def manifest_path_for(output: str | os.PathLike) -> Path:
    """Return the manifest path associated with a compressed output."""
    return Path(str(output) + MANIFEST_SUFFIX)


def find_manifest_for(output: str | os.PathLike) -> Optional[Path]:
    """Locate ``<output>.dfc.json`` if present."""
    p = manifest_path_for(output)
    return p if p.is_file() else None


def write_manifest(manifest: Manifest, output: str | os.PathLike) -> Path:
    """Write the manifest JSON next to the compressed output atomically."""
    path = manifest_path_for(output)
    if not manifest.created_utc:
        manifest.created_utc = datetime.now(timezone.utc).isoformat()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_manifest(path: str | os.PathLike) -> Manifest:
    """Load and validate a manifest file."""
    p = Path(path)
    if not p.is_file():
        raise ManifestError(f"manifest not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest is not valid JSON: {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError(f"manifest root must be an object: {p}")
    if data.get("version") != MANIFEST_VERSION:
        raise ManifestError(
            f"unsupported manifest version {data.get('version')!r} in {p}"
        )
    try:
        return Manifest.from_dict(data)
    except TypeError as exc:
        raise ManifestError(f"malformed manifest {p}: {exc}") from exc
