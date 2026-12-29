"""Workspace storage: UUID-token file registry under a temp/data dir.

Server filesystem paths are never exposed to clients; files are referenced
only by opaque tokens. Every resolved path is verified to live under the
workspace root (defense in depth against traversal).
"""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path

from dfc.errors import DfcError


class Workspace:
    def __init__(self, root: str | os.PathLike | None = None) -> None:
        if root is None:
            base = os.environ.get("DFC_WEB_DIR")
            root = base if base else Path(tempfile.gettempdir()) / "dfc-web"
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._tokens: dict[str, Path] = {}

    def job_dir(self, job_id: str) -> Path:
        d = self.root / "jobs" / job_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_upload(self, file_storage, job_id: str, role: str = "input") -> tuple[Path, str]:
        """Persist an uploaded file into the job dir; return (path, token)."""
        from dfc.web.security import safe_filename

        name = safe_filename(file_storage.filename)
        dest = self.job_dir(job_id) / f"{role}_{secrets.token_hex(4)}_{name}"
        file_storage.save(str(dest))
        return self.register(dest, job_id, role)

    def register(self, path: str | os.PathLike, job_id: str,
                 role: str = "output",
                 download_name: str | None = None) -> tuple[Path, str]:
        p = Path(path).resolve()
        if not str(p).startswith(str(self.root)):
            raise DfcError("refusing to register file outside workspace")
        token = secrets.token_urlsafe(24)
        self._tokens[token] = p
        meta = p.with_suffix(p.suffix + ".meta")
        meta.write_text(
            f"{job_id}\n{role}\n{p.name}\n{download_name or ''}\n",
            encoding="utf-8")
        return p, token

    def download_name(self, token: str) -> str | None:
        """Return the friendly download name recorded for ``token``."""
        p = self._tokens.get(token)
        if p is None:
            return None
        meta = Path(str(p) + ".meta")
        if not meta.is_file():
            return None
        lines = meta.read_text(encoding="utf-8").splitlines()
        if len(lines) >= 4 and lines[3]:
            return lines[3]
        return None

    def resolve(self, token: str) -> Path | None:
        """Map a token to a path inside the workspace, or None."""
        p = self._tokens.get(token)
        if p is None or not p.is_file():
            return None
        try:
            p.resolve().relative_to(self.root)
        except ValueError:
            return None
        return p

    def token_for_job_role(self, job_id: str, role: str) -> str | None:
        for tok, p in self._tokens.items():
            meta = Path(str(p) + ".meta")
            if meta.is_file():
                parts = meta.read_text(encoding="utf-8").splitlines()
                if len(parts) >= 2 and parts[0] == job_id and parts[1] == role:
                    return tok
        return None
