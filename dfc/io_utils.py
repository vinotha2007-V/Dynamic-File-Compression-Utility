"""Streaming I/O helpers: chunked reads, hashing, atomic writes, safe paths."""

from __future__ import annotations

import hashlib
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator

from dfc.errors import OutputExistsError

CHUNK_SIZE = 1024 * 1024  # 1 MiB default streaming chunk


def sha256_file(path: str | os.PathLike, chunk_size: int = CHUNK_SIZE) -> str:
    """Return the hex SHA-256 digest of a file, streaming."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def iter_chunks(fileobj: BinaryIO, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    """Yield fixed-size chunks from a binary file object."""
    while True:
        buf = fileobj.read(chunk_size)
        if not buf:
            break
        yield buf


@contextmanager
def atomic_output(dest: Path, force: bool = False,
                  tmp_info: list | None = None) -> Iterator[BinaryIO]:
    """Yield a writable file object for ``dest``.

    Data is written to a temporary file in the same directory and moved into
    place on success, so a failed compression never leaves a truncated output.
    Raises OutputExistsError if ``dest`` exists unless ``force`` is set.
    If ``tmp_info`` (a list) is given, the temp path is appended to it so
    callers can exclude the in-progress file from directory walks.
    """
    dest = Path(dest)
    if dest.exists() and not force:
        raise OutputExistsError(
            f"output already exists: {dest} (use force=True / --force to overwrite)"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=dest.name + ".", suffix=".tmp", dir=str(dest.parent)
    )
    if tmp_info is not None:
        tmp_info.append(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            yield f
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def unique_output_path(src: Path, suffix: str, out: str | os.PathLike | None = None) -> Path:
    """Compute the default output path ``src`` + ``suffix`` unless overridden."""
    if out is not None:
        return Path(out)
    return src.with_name(src.name + suffix)
