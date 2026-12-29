"""NDJSON (newline-delimited JSON) helpers.

Compression itself is codec-agnostic and streaming; these helpers validate
record boundaries so ``mode='ndjson'`` can warn on malformed input instead of
silently producing ambiguous output.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterator, Optional

from dfc.errors import DfcError

DEFAULT_MAX_LINE = 64 * 1024 * 1024  # guard against unbounded lines


def iter_ndjson_lines(path: str | os.PathLike,
                      max_line: int = DEFAULT_MAX_LINE) -> Iterator[bytes]:
    """Yield raw lines (without newline) from an NDJSON file, streaming."""
    with open(path, "rb") as f:
        for line in f:
            if len(line) > max_line:
                raise DfcError(f"NDJSON line exceeds {max_line} bytes in {path}")
            yield line.rstrip(b"\r\n")


def validate_ndjson(path: str | os.PathLike,
                    max_errors: int = 5,
                    max_line: int = DEFAULT_MAX_LINE) -> dict:
    """Validate that every non-empty line is a JSON value.

    Returns {"records": n, "errors": [...], "ok": bool}. Empty lines are
    skipped (common in NDJSON exports).
    """
    records = 0
    errors: list[dict] = []
    with open(path, "rb") as f:
        for lineno, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line:
                continue
            if len(line) > max_line:
                errors.append({"line": lineno, "error": "line too long"})
                if len(errors) >= max_errors:
                    break
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append({"line": lineno, "error": str(exc)})
                if len(errors) >= max_errors:
                    break
            records += 1
    return {"records": records, "errors": errors, "ok": not errors}


def ndjson_info(path: str | os.PathLike) -> dict:
    """Quick NDJSON summary used by the detector/strategy layer."""
    p = Path(path)
    size = p.stat().st_size
    sample = b""
    with open(p, "rb") as f:
        sample = f.read(64 * 1024)
    lines = [l for l in sample.split(b"\n") if l.strip()][:50]
    json_like = 0
    for l in lines:
        try:
            json.loads(l)
            json_like += 1
        except Exception:
            pass
    return {
        "is_ndjson": bool(lines) and json_like == len(lines),
        "sample_records": len(lines),
        "json_like_records": json_like,
        "size": size,
    }
