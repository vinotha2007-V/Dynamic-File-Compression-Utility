"""Upload security: filename validation, size limits, error sanitization."""

from __future__ import annotations

import os
import re

from werkzeug.utils import secure_filename

from dfc.errors import DfcError

# 200 MiB default; override with DFC_MAX_UPLOAD_MB env var.
DEFAULT_MAX_UPLOAD = 200 * 1024 * 1024


def max_upload_bytes() -> int:
    try:
        mb = int(os.environ.get("DFC_MAX_UPLOAD_MB", "200"))
    except ValueError:
        mb = 200
    return max(1, mb) * 1024 * 1024


def safe_filename(name: str | None) -> str:
    """Return a sanitized basename or raise DfcError."""
    if not name:
        raise DfcError("missing filename")
    base = secure_filename(os.path.basename(name.replace("\\", "/")))
    if not base or base in (".", ".."):
        raise DfcError(f"invalid filename: {name!r}")
    if len(base) > 200:
        raise DfcError("filename too long")
    return base


def check_size(size: int) -> None:
    limit = max_upload_bytes()
    if size <= 0:
        raise DfcError("empty upload")
    if size > limit:
        raise DfcError(
            f"file too large: {size} bytes exceeds limit of {limit} bytes "
            f"({limit // (1024*1024)} MiB; set DFC_MAX_UPLOAD_MB to change)"
        )


# Absolute-path patterns: Windows (C:\..., \\unc\...) and POSIX (/a/b/...)
# with at least one directory separator inside.
_WIN_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|]*")
_POSIX_PATH_RE = re.compile(r"/(?:[\w.\-]+/)+[\w.\-]*")


def _basename_token(path: str) -> str:
    base = path.replace("\\", "/").rstrip("/").split("/")[-1]
    return f"<{base}>" if base else "<path>"


def sanitize_error(text: str, root: str | os.PathLike | None = None) -> str:
    """Strip absolute filesystem paths from an error message.

    Replaces the workspace root with ``<workspace>`` and any remaining
    absolute path tokens with ``<basename>`` so server paths are never
    exposed to API clients.
    """
    if not text:
        return text
    if root is not None:
        # replace root plus any relative tail in one pass
        text = re.sub(re.escape(str(root)) + r"[^\s\"'<>|]*",
                      "<workspace>", text)
    text = _WIN_PATH_RE.sub(lambda m: _basename_token(m.group(0)), text)
    text = _POSIX_PATH_RE.sub(lambda m: _basename_token(m.group(0)), text)
    return text
