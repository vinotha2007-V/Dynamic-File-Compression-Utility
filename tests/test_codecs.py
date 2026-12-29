"""Round-trip tests for every codec."""
import os

import pytest

from dfc.codecs import CODEC_IDS, get_codec
from dfc.errors import CodecError


@pytest.mark.parametrize("codec_name", CODEC_IDS)
def test_codec_roundtrip_text(tmp_path, codec_name, text_data):
    codec = get_codec(codec_name)
    src = tmp_path / "in.txt"
    src.write_bytes(text_data)
    comp = tmp_path / f"in{codec.suffix}"
    with open(src, "rb") as i, open(comp, "wb") as o:
        codec.compress_stream(i, o, level=6)
    out = tmp_path / "out.bin"
    with open(comp, "rb") as i, open(out, "wb") as o:
        codec.decompress_stream(i, o)
    assert out.read_bytes() == text_data


@pytest.mark.parametrize("codec_name", CODEC_IDS)
def test_codec_roundtrip_binary(tmp_path, codec_name, binary_data):
    codec = get_codec(codec_name)
    src = tmp_path / "in.bin"
    src.write_bytes(binary_data)
    comp = tmp_path / "c.bin"
    with open(src, "rb") as i, open(comp, "wb") as o:
        codec.compress_stream(i, o, level=3)
    out = tmp_path / "out.bin"
    with open(comp, "rb") as i, open(out, "wb") as o:
        codec.decompress_stream(i, o)
    assert out.read_bytes() == binary_data


@pytest.mark.parametrize("codec_name", CODEC_IDS)
def test_codec_empty_file(tmp_path, codec_name):
    codec = get_codec(codec_name)
    comp = tmp_path / "empty.bin"
    import io
    with open(comp, "wb") as o:
        codec.compress_stream(io.BytesIO(b""), o)
    out = tmp_path / "out.bin"
    with open(comp, "rb") as i, open(out, "wb") as o:
        codec.decompress_stream(i, o)
    assert out.read_bytes() == b""


@pytest.mark.parametrize("codec_name", CODEC_IDS)
def test_codec_unicode(tmp_path, codec_name):
    codec = get_codec(codec_name)
    data = "héllo wörld —  — 🚀\n" * 500
    b = data.encode("utf-8")
    comp = tmp_path / "u.bin"
    import io
    with open(comp, "wb") as o:
        codec.compress_stream(io.BytesIO(b), o)
    out = tmp_path / "u.out"
    with open(comp, "rb") as i, open(out, "wb") as o:
        codec.decompress_stream(i, o)
    assert out.read_bytes() == b


def test_unknown_codec():
    with pytest.raises(CodecError):
        get_codec("rar")


def test_zstd_truncated_stream_detected(tmp_path):
    """Regression: stream_reader silently returned partial output on
    truncated zstd frames; decompressobj-based path must raise."""
    import io

    codec = get_codec("zstd")
    data = b"payload " * 50000
    comp = io.BytesIO()
    codec.compress_stream(io.BytesIO(data), comp)
    raw = comp.getvalue()
    trunc = raw[: len(raw) // 2]
    with pytest.raises(CodecError, match="truncated"):
        codec.decompress_stream(io.BytesIO(trunc), io.BytesIO())


def test_brotli_truncated_stream_detected(tmp_path):
    import io

    codec = get_codec("brotli")
    data = b"payload " * 50000
    comp = io.BytesIO()
    codec.compress_stream(io.BytesIO(data), comp)
    raw = comp.getvalue()
    trunc = raw[: len(raw) // 2]
    with pytest.raises(CodecError, match="truncated"):
        codec.decompress_stream(io.BytesIO(trunc), io.BytesIO())


def test_zstd_multiframe_decompress(tmp_path):
    """Concatenated independent frames (parallel output) must decode."""
    import io

    codec = get_codec("zstd")
    parts = [b"frame-one-" * 1000, b"frame-two-" * 1000, b"frame-three!"]
    buf = io.BytesIO()
    for p in parts:
        codec.compress_stream(io.BytesIO(p), buf)
    buf.seek(0)
    out = io.BytesIO()
    codec.decompress_stream(buf, out)
    assert out.getvalue() == b"".join(parts)


def test_level_clamping():
    for name in CODEC_IDS:
        c = get_codec(name)
        assert c.min_level <= c.clamp_level(999) <= c.max_level
        assert c.min_level <= c.clamp_level(-5) <= c.max_level
