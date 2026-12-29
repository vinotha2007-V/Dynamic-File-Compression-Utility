"""Manifest, verification, corruption, and integrity tests."""
import json
import os
from pathlib import Path

import pytest

import dfc
from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.errors import ManifestError, VerificationError
from dfc.manifest import MANIFEST_SUFFIX, load_manifest, manifest_path_for
from dfc.verify import verify_file


@pytest.mark.parametrize("codec", ["gzip", "bz2", "lzma", "zstd", "brotli"])
def test_manifest_written_and_loadable(tmp_path, text_data, codec):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec=codec, force=True)
    mpath = Path(res["manifest"])
    assert mpath.name.endswith(MANIFEST_SUFFIX)
    man = load_manifest(mpath)
    assert man.codec == codec
    assert man.original_size == len(text_data)
    assert man.compressed_size == Path(res["output"]).stat().st_size
    assert man.original_sha256
    assert man.compressed_sha256
    assert 0 < man.compression_ratio <= 1.5


def test_verify_file_ok(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="zstd", force=True)
    report = verify_file(res["manifest"])
    assert report["ok"] is True
    # also via compressed path
    report2 = verify_file(res["output"])
    assert report2["ok"] is True


def test_corrupted_compressed_file(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="gzip", force=True)
    # corrupt middle of file
    p = Path(res["output"])
    data = bytearray(p.read_bytes())
    data[len(data) // 2] ^= 0xFF
    p.write_bytes(bytes(data))
    with pytest.raises(VerificationError):
        verify_file(res["manifest"])


def test_truncated_compressed_file(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="zstd", force=True)
    p = Path(res["output"])
    p.write_bytes(p.read_bytes()[: len(p.read_bytes()) // 2])
    with pytest.raises(Exception):
        verify_file(res["manifest"])


def test_checksum_mismatch_detection(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="bz2", force=True)
    # tamper manifest checksum
    mpath = Path(res["manifest"])
    man = json.loads(mpath.read_text())
    man["compressed_sha256"] = "0" * 64
    mpath.write_text(json.dumps(man))
    with pytest.raises(VerificationError):
        verify_file(str(mpath))


def test_manifest_codec_mismatch(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="gzip", force=True)
    mpath = Path(res["manifest"])
    man = json.loads(mpath.read_text())
    man["codec"] = "lzma"
    mpath.write_text(json.dumps(man))
    with pytest.raises(Exception):
        verify_file(str(mpath))


def test_missing_manifest(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="gzip", force=True)
    Path(res["manifest"]).unlink()
    with pytest.raises(ManifestError):
        verify_file(res["output"])


def test_invalid_manifest_json(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="gzip", force=True)
    Path(res["manifest"]).write_text("{not json")
    with pytest.raises(ManifestError):
        verify_file(res["manifest"])


def test_atomic_output_no_partial(tmp_path, text_data):
    """A failed compression must not leave a truncated output file."""
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    out = tmp_path / "out.gz"
    # force a codec failure by passing a dictionary to a non-dict codec
    (tmp_path / "d.dict").write_bytes(b"dummy")
    with pytest.raises(Exception):
        compress_file(src, codec="gzip", dictionary=str(tmp_path / "d.dict"),
                      output=out, force=True)
    assert not out.exists()
    # no stray .tmp files
    assert not list(tmp_path.glob("*.tmp"))
