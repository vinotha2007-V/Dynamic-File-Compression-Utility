"""Parallel compression for zstd via independent concatenated frames.

Each worker compresses one uncompressed chunk into its own zstd frame
(``ZstdCompressor.compress`` emits a complete, self-contained frame).
Frames are written to the output strictly in input order, and
``ZstdDecompressor.stream_reader`` decodes concatenated frames
transparently, so decompression needs no special handling.

Thread-based parallelism is used because the zstd C extension releases the
GIL during compression.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from dfc.errors import CodecError

try:
    import zstandard as zstd
except ImportError:  # pragma: no cover
    zstd = None

# Below this size parallel overhead outweighs gains.
PARALLEL_THRESHOLD = 8 * 1024 * 1024

ProgressCb = Optional[Callable[[int, int], None]]  # (bytes_done, total)


def _compress_chunk(args) -> bytes:
    path, offset, length, level, dict_data = args
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read(length)
    if zstd is None:
        raise CodecError("zstandard package is not installed")
    cctx = zstd.ZstdCompressor(level=level, dict_data=dict_data)
    return cctx.compress(data)


def compress_zstd_parallel(
    src_path: str | os.PathLike,
    dst,
    level: int = 3,
    chunk_size: int = 4 * 1024 * 1024,
    workers: int = 4,
    dict_data: Optional[bytes] = None,
    progress: ProgressCb = None,
) -> None:
    """Compress ``src_path`` to ``dst`` as concatenated zstd frames.

    ``workers`` frames are compressed concurrently; output ordering matches
    input ordering exactly.
    """
    if zstd is None:
        raise CodecError("zstandard package is not installed")
    path = Path(src_path)
    size = path.stat().st_size
    if size == 0:
        cctx = zstd.ZstdCompressor(level=level, dict_data=dict_data)
        dst.write(cctx.compress(b""))
        return

    workers = max(1, min(workers, os.cpu_count() or 1))
    # Aim for ~4 chunks per worker so ordering write-back stays busy.
    chunk = max(chunk_size, (size + workers * 4 - 1) // (workers * 4))
    chunks = []
    off = 0
    while off < size:
        length = min(chunk, size - off)
        chunks.append((str(path), off, length, level, dict_data))
        off += length

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for frame in pool.map(_compress_chunk, chunks):
            dst.write(frame)
            done += 1
            if progress:
                progress(done * chunk, size)
