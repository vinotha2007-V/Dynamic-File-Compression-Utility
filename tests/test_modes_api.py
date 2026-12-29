"""Tests for compression modes, API, detection, and streaming."""
import json
import os
import random
from pathlib import Path

import pytest

import dfc
from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.detection import detect_file
from dfc.errors import OutputExistsError
from dfc.strategies import MODES, select_strategy


@pytest.mark.parametrize("mode", ["auto", "fast", "balanced", "max", "ndjson"])
def test_all_modes_roundtrip(tmp_path, text_data, mode):
    src = tmp_path / "data.txt"
    src.write_bytes(text_data)
    res = compress_file(src, mode=mode, force=True)
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == text_data
    assert res["codec"] in ("gzip", "bz2", "lzma", "zstd", "brotli")


def test_mode_codec_mapping(tmp_path, text_data):
    src = tmp_path / "d.txt"
    src.write_bytes(text_data)
    assert compress_file(src, mode="fast", force=True)["codec"] == "zstd"
    assert compress_file(src, mode="max", force=True)["codec"] == "lzma"
    assert compress_file(src, mode="balanced", force=True)["codec"] == "zstd"


def test_codec_override(tmp_path, text_data):
    src = tmp_path / "d.txt"
    src.write_bytes(text_data)
    for codec in ("gzip", "bz2", "lzma", "zstd", "brotli"):
        res = compress_file(src, mode="auto", codec=codec, force=True)
        assert res["codec"] == codec
        out = decompress_file(res["output"], force=True)
        assert Path(out["output"]).read_bytes() == text_data


def test_public_api(tmp_path, text_data):
    src = tmp_path / "api.csv"
    src.write_bytes(text_data)
    result = dfc.compress_file(str(src), mode="auto")
    assert "output" in result and "manifest" in result
    dec = dfc.decompress_file(result["output"], force=True)
    assert Path(dec["output"]).read_bytes() == text_data
    report = dfc.verify_file(result["manifest"])
    assert report["ok"] is True


def test_special_filename(tmp_path, text_data):
    src = tmp_path / "my file (v2) [final].TXT"
    src.write_bytes(text_data)
    res = compress_file(src, mode="auto", force=True)
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == text_data


def test_unicode_filename(tmp_path, text_data):
    src = tmp_path / "--🚀.txt"
    src.write_bytes(text_data)
    res = compress_file(src, mode="auto", force=True)
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == text_data


def test_nested_output_dir(tmp_path, text_data):
    src = tmp_path / "in" / "deep" / "file.log"
    src.parent.mkdir(parents=True)
    src.write_bytes(text_data)
    out = tmp_path / "out" / "nested" / "packed.gz"
    res = compress_file(src, codec="gzip", output=out, force=True)
    assert Path(res["output"]).read_bytes() != b""
    dec = decompress_file(res["output"], output=tmp_path / "restored.log",
                          force=True)
    assert Path(dec["output"]).read_bytes() == text_data


def test_overwrite_protection(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="gzip", force=True)
    with pytest.raises(OutputExistsError):
        compress_file(src, codec="gzip", force=False)
    # decompress also protects
    with pytest.raises(OutputExistsError):
        decompress_file(res["output"], force=False)


def test_already_compressed_warning(tmp_path):
    rng = random.Random(7)
    data = rng.randbytes(1024 * 1024)  # incompressible
    src = tmp_path / "rand.bin"
    src.write_bytes(data)
    res = compress_file(src, codec="gzip", force=True)
    assert any("compressed" in w for w in res["warnings"])


def test_detection_report(tmp_path, text_data):
    src = tmp_path / "report.txt"
    src.write_bytes(text_data)
    rep = detect_file(src)
    assert rep.is_text is True
    assert rep.entropy < 6.0
    assert rep.reasons

    binf = tmp_path / "rand.bin"
    binf.write_bytes(random.Random(3).randbytes(100000))
    brep = detect_file(binf)
    assert brep.is_text is False
    assert brep.entropy > 7.5


def test_empty_file_roundtrip(tmp_path):
    src = tmp_path / "empty.txt"
    src.write_bytes(b"")
    for codec in ("gzip", "zstd", "lzma"):
        res = compress_file(src, codec=codec, force=True)
        out = decompress_file(res["output"], force=True)
        assert Path(out["output"]).read_bytes() == b""


def test_large_file_streaming(tmp_path):
    # ~8 MiB of compressible data — exercises chunked streaming
    chunk = (b"The quick brown fox jumps over the lazy dog. " * 200 + b"\n")
    data = chunk * 4000  # ~44 MB? keep moderate: chunk is ~9KB, *4000 = 36MB
    data = data[: 8 * 1024 * 1024]
    src = tmp_path / "big.log"
    src.write_bytes(data)
    res = compress_file(src, codec="zstd", chunk_size=1024 * 256, force=True)
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).stat().st_size == len(data)
    # spot-check content via sha256
    import hashlib
    assert hashlib.sha256(Path(out["output"]).read_bytes()).hexdigest() == \
        hashlib.sha256(data).hexdigest()


def test_invalid_mode(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    with pytest.raises(ValueError):
        compress_file(src, mode="bogus")


def test_missing_file(tmp_path):
    with pytest.raises(Exception):
        compress_file(tmp_path / "nope.bin")


def test_select_strategy_explainable(tmp_path, text_data):
    src = tmp_path / "s.txt"
    src.write_bytes(text_data)
    rep = detect_file(src)
    st = select_strategy(rep, "auto")
    assert st.codec in ("gzip", "bz2", "lzma", "zstd", "brotli")
    assert st.reasons and st.explain()


def test_detect_file_rejects_directory(tmp_path):
    from dfc.detection import detect_file
    from dfc.errors import DfcError

    with pytest.raises(DfcError):
        detect_file(tmp_path)


def test_csv_json_files(tmp_path):
    csv_data = b"id,name,val\n" + b"1,alice,3.14\n" * 5000
    src = tmp_path / "data.csv"
    src.write_bytes(csv_data)
    res = compress_file(src, mode="auto", force=True)
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == csv_data
