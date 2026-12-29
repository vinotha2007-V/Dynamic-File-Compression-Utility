"""Archive support: TAR + Zstandard with safe extraction.

Archives are regular ``.tar.zst`` files produced by streaming the tar stream
through the zstd codec. Extraction uses ``tarfile``'s ``data`` filter
(Python 3.12+) which blocks path traversal, absolute paths, and unsafe links.
"""

from __future__ import annotations

import os
import tarfile
import time
from pathlib import Path
from typing import Optional

from dfc import codecs
from dfc.codecs import get_codec
from dfc.errors import DfcError, UnsafeArchiveError
from dfc.io_utils import atomic_output, unique_output_path
from dfc.manifest import Manifest, write_manifest

ZSTD_SUFFIX = ".tar.zst"


def archive_path(
    folder: str | os.PathLike,
    output: Optional[str | os.PathLike] = None,
    level: int = 3,
    force: bool = False,
    progress: bool = False,
) -> dict:
    """Compress a directory into a ``.tar.zst`` archive."""
    src = Path(folder)
    if not src.is_dir():
        raise DfcError(f"not a directory: {src}")

    dest = Path(output) if output is not None else unique_output_path(src, ZSTD_SUFFIX)
    codec = get_codec("zstd")

    t0 = time.perf_counter()
    tmp_info: list = []

    with atomic_output(dest, force=force, tmp_info=tmp_info) as dst:
        if codecs.zstd is None:
            raise DfcError("zstandard is required for archives")
        cctx = codecs.zstd.ZstdCompressor(level=level)
        with cctx.stream_writer(dst, closefd=False) as zw:
            # tarfile 'w|' writes an uncompressed tar stream to zw.
            # never archive the in-progress output temp file
            tmp_out = Path(tmp_info[0]).resolve() if tmp_info else None
            with tarfile.open(fileobj=zw, mode="w|") as tar:
                base = src.resolve()
                for root, dirs, files in os.walk(base):
                    dirs.sort()
                    files.sort()
                    root_path = Path(root)
                    # never archive the in-progress output temp file
                    files = [f for f in files
                             if (root_path / f).resolve() != tmp_out]
                    # include directory entries (preserves empty dirs)
                    rel_dir = root_path.relative_to(base)
                    if str(rel_dir) != ".":
                        tar.add(root_path, arcname=str(rel_dir), recursive=False)
                    for name in files:
                        fpath = root_path / name
                        arc = str(fpath.relative_to(base))
                        tar.add(fpath, arcname=arc, recursive=False)
    elapsed = time.perf_counter() - t0

    compressed_size = dest.stat().st_size
    # original size = sum of file sizes
    original_size = sum(
        f.stat().st_size for f in src.rglob("*") if f.is_file()
    )
    ratio = (compressed_size / original_size) if original_size else 0.0
    from dfc.io_utils import sha256_file

    manifest = Manifest(
        codec="zstd",
        level=level,
        mode="archive",
        original_name=src.name,
        original_size=original_size,
        compressed_size=compressed_size,
        compression_ratio=round(ratio, 6),
        # archives are directories: no single original hash; the compressed
        # artifact itself is still checksum-protected.
        original_sha256="",
        compressed_sha256=sha256_file(dest),
        extra={"archive": True, "format": "tar.zst"},
    )
    mpath = write_manifest(manifest, dest)

    return {
        "output": str(dest),
        "manifest": str(mpath),
        "codec": "zstd",
        "mode": "archive",
        "original_size": original_size,
        "compressed_size": compressed_size,
        "ratio": round(ratio, 6),
        "elapsed": round(elapsed, 4),
        "warnings": [],
        "reasons": [f"archive mode: tar + zstd level {level}"],
    }


def extract_archive(
    archive: str | os.PathLike,
    dest: str | os.PathLike,
    force: bool = False,
) -> dict:
    """Safely extract a ``.tar.zst`` archive.

    Uses tarfile's ``data`` extraction filter which rejects absolute paths,
    ``..`` traversal, and dangerous link targets.
    """
    src = Path(archive)
    if not src.is_file():
        raise DfcError(f"not a file: {src}")
    out_dir = Path(dest)
    if out_dir.exists() and any(out_dir.iterdir()) and not force:
        raise DfcError(
            f"destination {out_dir} is not empty (use force=True to merge)"
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    codec = get_codec("zstd")
    t0 = time.perf_counter()
    with open(src, "rb") as comp:
        # decompress into a temp uncompressed tar, streaming
        tmp_tar = out_dir.parent / (out_dir.name + ".tar.tmp")
        try:
            with open(tmp_tar, "wb") as tar_f:
                codec.decompress_stream(comp, tar_f)
            _safe_extract_tar(tmp_tar, out_dir)
        finally:
            try:
                tmp_tar.unlink()
            except OSError:
                pass
    elapsed = time.perf_counter() - t0

    n_files = sum(1 for f in out_dir.rglob("*") if f.is_file())
    return {"output": str(out_dir), "files": n_files, "elapsed": round(elapsed, 4)}


def _safe_extract_tar(tar_path: Path, out_dir: Path) -> None:
    """Extract tar with traversal protection."""
    try:
        with tarfile.open(tar_path, "r:") as tar:
            # Python 3.12+ 'data' filter blocks path traversal & unsafe links.
            tar.extractall(out_dir, filter="data")
    except tarfile.TarError as exc:
        raise UnsafeArchiveError(f"unsafe or corrupt archive {tar_path}: {exc}") from exc
    except TypeError:
        # Python < 3.12 fallback: manual member validation
        _extract_with_manual_filter(tar_path, out_dir)


def _extract_with_manual_filter(tar_path: Path, out_dir: Path) -> None:
    out_resolved = out_dir.resolve()
    with tarfile.open(tar_path, "r:") as tar:
        for member in tar.getmembers():
            target = (out_dir / member.name).resolve()
            if not str(target).startswith(str(out_resolved) + os.sep) and target != out_resolved:
                raise UnsafeArchiveError(
                    f"archive member escapes destination: {member.name}"
                )
            if member.issym() or member.islnk():
                link_target = (target.parent / member.linkname).resolve()
                if not str(link_target).startswith(str(out_resolved)):
                    raise UnsafeArchiveError(
                        f"archive link escapes destination: {member.name} -> {member.linkname}"
                    )
            tar.extract(member, out_dir)
