"""Zstandard dictionary training and loading.

Dictionaries are raw ``.dict`` files (zstd dict magic 0xEC30A437). They are
recorded in manifests by SHA-256 so decompression can verify compatibility.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Iterable

from dfc.errors import DictionaryError

try:
    import zstandard as zstd
except ImportError:  # pragma: no cover
    zstd = None

ZSTD_DICT_MAGIC = b"\x37\xa4\x30\xec"  # little-endian 0xEC30A437
MIN_DICT_SIZE = 1024
MAX_DICT_SIZE = 112 * 1024
DEFAULT_DICT_SIZE = 16 * 1024


def _require_zstd() -> None:
    if zstd is None:
        raise DictionaryError("zstandard package is not installed")


def is_zstd_dict(data: bytes) -> bool:
    return data[:4] == ZSTD_DICT_MAGIC


def dict_bytes(dict_obj) -> bytes:
    """Return raw dictionary bytes from a ZstdCompressionDict or bytes."""
    if hasattr(dict_obj, "as_bytes"):
        return dict_obj.as_bytes()
    return bytes(dict_obj)


def dict_sha256(dict_obj) -> str:
    return hashlib.sha256(dict_bytes(dict_obj)).hexdigest()


def load_dict(path: str | os.PathLike):
    """Load and validate a zstd dictionary file.

    Returns a ``zstd.ZstdCompressionDict`` usable as ``dict_data``.
    """
    _require_zstd()
    p = Path(path)
    if not p.is_file():
        raise DictionaryError(f"dictionary not found: {p}")
    data = p.read_bytes()
    if len(data) < 32:
        raise DictionaryError(f"dictionary too small ({len(data)} bytes): {p}")
    if not is_zstd_dict(data):
        raise DictionaryError(
            f"file does not look like a zstandard dictionary (bad magic): {p}"
        )
    try:
        return zstd.ZstdCompressionDict(data)
    except Exception as exc:
        raise DictionaryError(f"invalid zstandard dictionary {p}: {exc}") from exc


def train_dictionary(
    samples: Iterable[str | os.PathLike],
    output: str | os.PathLike,
    dict_size: int = DEFAULT_DICT_SIZE,
) -> dict:
    """Train a zstd dictionary from sample files.

    ``samples`` are read as bytes (each capped at 1 MiB for safety).
    Returns a dict with output path, size, and sample count.
    """
    _require_zstd()
    if not (MIN_DICT_SIZE <= dict_size <= MAX_DICT_SIZE):
        raise DictionaryError(
            f"dict_size must be between {MIN_DICT_SIZE} and {MAX_DICT_SIZE} bytes"
        )

    sample_data: list[bytes] = []
    total = 0
    for s in samples:
        p = Path(s)
        if not p.is_file():
            continue
        data = p.read_bytes()[: 1024 * 1024]
        if data:
            sample_data.append(data)
            total += len(data)

    # zstd's fastCover trainer requires at least ~7 samples to be meaningful.
    if len(sample_data) < 8:
        raise DictionaryError(
            f"insufficient training samples: need at least 8 non-empty files, "
            f"got {len(sample_data)}"
        )
    if total < dict_size:
        raise DictionaryError(
            f"total sample data ({total} bytes) is smaller than requested "
            f"dictionary size ({dict_size} bytes); reduce --dict-size"
        )

    try:
        trained = zstd.train_dictionary(dict_size, sample_data)
    except Exception as exc:
        raise DictionaryError(f"dictionary training failed: {exc}") from exc
    dict_bytes = (
        trained.as_bytes() if hasattr(trained, "as_bytes") else bytes(trained)
    )
    if not is_zstd_dict(dict_bytes):
        raise DictionaryError("training produced a malformed dictionary")

    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_bytes(dict_bytes)
    os.replace(tmp, out)

    return {
        "output": str(out),
        "dict_size": len(dict_bytes),
        "sample_count": len(sample_data),
        "sample_bytes": total,
        "sha256": dict_sha256(dict_bytes),
    }
