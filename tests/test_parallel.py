"""Parallel zstd multi-frame compression tests."""
import hashlib
import os
import random
from pathlib import Path

import pytest

from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.parallel import PARALLEL_THRESHOLD, compress_zstd_parallel
from dfc.codecs import get_codec


def _big_compressible(size: int) -> bytes:
    rng = random.Random(9)
    words = [rng.randbytes(8).hex() for _ in range(200)]
    line = " ".join(words[:20]) + "\n"
    return (line * (size // len(line) + 1)).encode()[:size]


def test_parallel_frames_roundtrip(tmp_path):
    pytest.importorskip("zstandard")
    data = _big_compressible(PARALLEL_THRESHOLD + 1024 * 1024)
    src = tmp_path / "big.txt"
    src.write_bytes(data)
    dst = tmp_path / "big.zst"
    with open(dst, "wb") as o:
        compress_zstd_parallel(src, o, level=3, chunk_size=1024 * 1024,
                               workers=4)
    # decompress concatenated frames
    out = tmp_path / "big.out"
    codec = get_codec("zstd")
    with open(dst, "rb") as i, open(out, "wb") as o:
        codec.decompress_stream(i, o)
    assert out.read_bytes() == data


def test_parallel_via_compress_file(tmp_path):
    pytest.importorskip("zstandard")
    data = _big_compressible(PARALLEL_THRESHOLD + 512 * 1024)
    src = tmp_path / "big.log"
    src.write_bytes(data)
    res = compress_file(src, codec="zstd", workers=4, force=True)
    assert res["parallel"] is True
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).stat().st_size == len(data)
    assert hashlib.sha256(Path(out["output"]).read_bytes()).hexdigest() == \
        hashlib.sha256(data).hexdigest()


def test_parallel_small_file_not_used(tmp_path, text_data):
    src = tmp_path / "small.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="zstd", workers=8, force=True)
    # below threshold -> single stream path
    assert res["parallel"] is False
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == text_data
