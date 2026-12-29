import json
import os
import random
from pathlib import Path

import pytest

from dfc.compressor import compress_file
from dfc.decompressor import decompress_file


@pytest.fixture
def text_data() -> bytes:
    words = ("lorem ipsum dolor sit amet consectetur adipiscing elit "
             "compression streaming archive manifest").split()
    rng = random.Random(0)
    return ("\n".join(" ".join(rng.choice(words) for _ in range(10))
                      for _ in range(2000))).encode()


@pytest.fixture
def binary_data() -> bytes:
    rng = random.Random(1)
    return rng.randbytes(512 * 1024)


@pytest.fixture
def make_file(tmp_path):
    def _make(name: str, data: bytes) -> Path:
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p
    return _make


@pytest.fixture
def roundtrip(tmp_path):
    """compress -> decompress -> compare helper."""
    def _rt(data: bytes, name="f.bin", mode="auto", **kw):
        src = tmp_path / name
        src.write_bytes(data)
        res = compress_file(src, mode=mode, force=True, **kw)
        out = decompress_file(res["output"], force=True)
        return res, Path(out["output"]).read_bytes()
    return _rt
