"""Archive creation, extraction, traversal safety, and NDJSON tests."""
import io
import json
import os
import tarfile
from pathlib import Path

import pytest

from dfc.archive import extract_archive
from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.errors import UnsafeArchiveError


def _make_tree(root: Path) -> None:
    (root / "a" / "b" / "c").mkdir(parents=True)
    (root / "a" / "file1.txt").write_text("hello " * 500)
    (root / "a" / "b" / "file2.log").write_text("log line\n" * 1000)
    (root / "a" / "b" / "c" / "deep.bin").write_bytes(os.urandom(4096))
    (root / "empty_dir").mkdir()
    (root / "top.txt").write_text("root file")


def test_archive_roundtrip(tmp_path):
    src = tmp_path / "folder"
    _make_tree(src)
    res = compress_file(src, mode="archive", force=True)
    assert res["output"].endswith(".tar.zst")
    dest = tmp_path / "restored"
    out = extract_archive(res["output"], dest)
    assert (dest / "top.txt").read_text() == "root file"
    assert (dest / "a" / "file1.txt").read_text() == "hello " * 500
    assert (dest / "a" / "b" / "c" / "deep.bin").read_bytes() == \
        (src / "a" / "b" / "c" / "deep.bin").read_bytes()
    assert (dest / "empty_dir").is_dir()
    assert out["files"] >= 4


def test_archive_empty_folder(tmp_path):
    src = tmp_path / "empty"
    src.mkdir()
    res = compress_file(src, mode="archive", force=True)
    dest = tmp_path / "out"
    extract_archive(res["output"], dest)
    assert dest.is_dir()


def test_archive_nested_and_special_names(tmp_path):
    src = tmp_path / "tree"
    (src / "sub dir" / "ünïcode name.txt").parent.mkdir(parents=True)
    (src / "sub dir" / "ünïcode name.txt").write_text("unicode ✓", encoding="utf-8")
    (src / "weird [name].dat").write_bytes(b"\x00\x01\x02")
    res = compress_file(src, mode="archive", force=True)
    dest = tmp_path / "x"
    extract_archive(res["output"], dest)
    assert (dest / "sub dir" / "ünïcode name.txt").read_text(encoding="utf-8") == "unicode ✓"
    assert (dest / "weird [name].dat").read_bytes() == b"\x00\x01\x02"


def test_archive_path_traversal_blocked(tmp_path):
    """A malicious tar with ../ members must not escape the destination."""
    # craft an evil tar.zst manually
    evil_tar = tmp_path / "evil.tar"
    with tarfile.open(evil_tar, "w") as tar:
        data = b"pwned"
        info = tarfile.TarInfo(name="../escape.txt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    # compress tar with zstd via dfc codec
    from dfc.codecs import get_codec

    zst_path = tmp_path / "evil.tar.zst"
    codec = get_codec("zstd")
    with open(evil_tar, "rb") as i, open(zst_path, "wb") as o:
        codec.compress_stream(i, o)
    dest = tmp_path / "safe"
    dest.mkdir()
    with pytest.raises(Exception):
        extract_archive(zst_path, dest)
    # nothing may have been written outside dest
    assert not (tmp_path / "escape.txt").exists()


def test_extract_nonempty_without_force(tmp_path):
    src = tmp_path / "d"
    _make_tree(src)
    res = compress_file(src, mode="archive", force=True)
    dest = tmp_path / "occ"
    dest.mkdir()
    (dest / "existing.txt").write_text("x")
    with pytest.raises(Exception):
        extract_archive(res["output"], dest, force=False)
    # with force it merges
    extract_archive(res["output"], dest, force=True)
    assert (dest / "top.txt").exists()


def test_archive_excludes_own_temp_output(tmp_path):
    """Regression: archiving a folder that receives the output inside it
    must not include the in-progress atomic temp file."""
    src = tmp_path / "tree"
    _make_tree(src)
    out = src / "tree.tar.zst"  # output inside the archived folder
    res = compress_file(src, mode="archive", output=out, force=True)
    dest = tmp_path / "out2"
    extract_archive(res["output"], dest)
    leftovers = [p for p in dest.rglob("*") if p.suffix == ".tmp" or ".tmp" in p.name]
    assert not leftovers, f"temp file leaked into archive: {leftovers}"


def test_archive_manifest_verifies(tmp_path):
    """Regression: archive manifests stored empty checksums so verify
    always failed. compressed_sha256 is now recorded."""
    from dfc.verify import verify_file

    src = tmp_path / "d"
    _make_tree(src)
    res = compress_file(src, mode="archive", force=True)
    report = verify_file(res["manifest"])
    assert report["ok"] is True
    names = [c["name"] for c in report["checks"]]
    assert "compressed_sha256" in names
    # round-trip skipped for archives (no single original hash)
    assert any(c["name"] == "roundtrip" for c in report["checks"])


def test_decompress_tar_zst_no_verify_error(tmp_path):
    """decompress_file on .tar.zst must not fail on empty original hash."""
    src = tmp_path / "d"
    _make_tree(src)
    res = compress_file(src, mode="archive", force=True)
    out = decompress_file(res["output"], output=tmp_path / "copy.tar",
                          force=True)
    assert Path(out["output"]).stat().st_size > 0


def test_archive_manifest(tmp_path):
    src = tmp_path / "d"
    _make_tree(src)
    res = compress_file(src, mode="archive", force=True)
    assert Path(res["manifest"]).is_file()


def test_ndjson_mode_roundtrip(tmp_path):
    lines = [json.dumps({"id": i, "v": i * 1.5}) for i in range(5000)]
    data = ("\n".join(lines) + "\n").encode()
    src = tmp_path / "events.ndjson"
    src.write_bytes(data)
    res = compress_file(src, mode="ndjson", force=True)
    assert res["ndjson"]["ok"] is True
    assert res["ndjson"]["records"] == 5000
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == data


def test_ndjson_malformed_warns(tmp_path):
    data = b'{"a":1}\nnot json\n{"b":2}\n'
    src = tmp_path / "bad.ndjson"
    src.write_bytes(data)
    res = compress_file(src, mode="ndjson", force=True)
    assert res["ndjson"]["ok"] is False
    assert any("ndjson" in w for w in res["warnings"])
    # bytes still round-trip exactly
    out = decompress_file(res["output"], force=True)
    assert Path(out["output"]).read_bytes() == data
