"""Dictionary training, reuse, and failure-mode tests."""
from pathlib import Path

import pytest

from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.dictionary import (DEFAULT_DICT_SIZE, dict_sha256, is_zstd_dict,
                            load_dict, train_dictionary)
from dfc.errors import CodecError, DictionaryError
from dfc.verify import verify_file


def _make_samples(tmp_path, n=8, size=8192):
    samples = []
    for i in range(n):
        # similar-but-not-identical logs -> good dictionary material
        p = tmp_path / f"sample_{i}.log"
        p.write_bytes((
            f"2024-01-{i+1:02d} INFO worker-{i} processed batch "
            "with status=ok latency=12ms\n"
        ).encode() * (size // 80 + 1))
        samples.append(p)
    return samples


def test_train_and_reuse_dictionary(tmp_path, text_data):
    samples = _make_samples(tmp_path)
    dict_path = tmp_path / "model.dict"
    info = train_dictionary(samples, dict_path)
    assert dict_path.is_file()
    # zstd may return a smaller dict than requested for repetitive samples
    assert 0 < info["dict_size"] <= DEFAULT_DICT_SIZE
    assert info["sample_count"] == len(samples)
    raw = dict_path.read_bytes()
    assert is_zstd_dict(raw)
    assert dict_sha256(raw) == info["sha256"]

    # compress with dict
    src = tmp_path / "logs.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="zstd", dictionary=str(dict_path), force=True)
    assert res["codec"] == "zstd"
    out = decompress_file(res["output"], dictionary=str(dict_path), force=True)
    assert Path(out["output"]).read_bytes() == text_data
    assert verify_file(res["manifest"], dictionary=str(dict_path))["ok"]


def test_missing_dictionary_file(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    with pytest.raises(DictionaryError):
        compress_file(src, codec="zstd", dictionary=str(tmp_path / "nope.dict"),
                      force=True)


def test_invalid_dictionary_file(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    bad = tmp_path / "bad.dict"
    bad.write_bytes(b"this is not a dictionary")
    with pytest.raises(DictionaryError):
        load_dict(bad)


def test_insufficient_samples(tmp_path):
    samples = _make_samples(tmp_path, n=5)
    with pytest.raises(DictionaryError, match="insufficient"):
        train_dictionary(samples, tmp_path / "d.dict")


def test_dict_size_validation(tmp_path):
    samples = _make_samples(tmp_path)
    with pytest.raises(DictionaryError):
        train_dictionary(samples, tmp_path / "d.dict", dict_size=10)
    with pytest.raises(DictionaryError):
        train_dictionary(samples, tmp_path / "d.dict", dict_size=10**9)


def test_dict_too_small_total(tmp_path):
    # tiny samples, big dict
    samples = []
    for i in range(6):
        p = tmp_path / f"t{i}.txt"
        p.write_bytes(b"tiny")
        samples.append(p)
    with pytest.raises(DictionaryError):
        train_dictionary(samples, tmp_path / "d.dict", dict_size=DEFAULT_DICT_SIZE)


def test_dict_with_wrong_codec(tmp_path, text_data):
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    samples = _make_samples(tmp_path)
    dp = tmp_path / "d.dict"
    train_dictionary(samples, dp)
    with pytest.raises(CodecError):
        compress_file(src, codec="gzip", dictionary=str(dp), force=True)


def test_decompress_dict_file_requires_dict(tmp_path, text_data):
    """A dict-compressed file cannot be decompressed without the dictionary."""
    samples = _make_samples(tmp_path)
    dp = tmp_path / "model.dict"
    train_dictionary(samples, dp)
    src = tmp_path / "f.txt"
    src.write_bytes(text_data)
    res = compress_file(src, codec="zstd", dictionary=str(dp), force=True)
    # remove any sibling .dict guessable
    with pytest.raises(Exception):
        decompress_file(res["output"], force=True, verify=False)
