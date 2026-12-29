"""CLI tests via click's CliRunner."""
import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from dfc.cli import main
from dfc.compressor import compress_file


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def sample(tmp_path):
    p = tmp_path / "cli_test.txt"
    p.write_bytes(("hello dfc cli\n" * 3000).encode())
    return p


def test_cli_help(runner):
    res = runner.invoke(main, ["--help"])
    assert res.exit_code == 0
    for cmd in ("compress", "decompress", "verify", "train-dict",
                "archive", "extract", "info", "benchmark"):
        assert cmd in res.output


def test_cli_compress_decompress_verify(runner, sample, tmp_path):
    out = tmp_path / "cli_test.txt.gz"
    res = runner.invoke(main, ["compress", str(sample), "--codec", "gzip",
                               "-o", str(out)])
    assert res.exit_code == 0, res.output
    assert out.is_file()
    assert Path(str(out) + ".dfc.json").is_file()

    dec = tmp_path / "restored.txt"
    res = runner.invoke(main, ["decompress", str(out), "-o", str(dec)])
    assert res.exit_code == 0, res.output
    assert dec.read_bytes() == sample.read_bytes()

    res = runner.invoke(main, ["verify", str(out) + ".dfc.json"])
    assert res.exit_code == 0
    assert "PASSED" in res.output


def test_cli_compress_no_overwrite(runner, sample, tmp_path):
    out = tmp_path / "x.gz"
    runner.invoke(main, ["compress", str(sample), "--codec", "gzip",
                         "-o", str(out)])
    res = runner.invoke(main, ["compress", str(sample), "--codec", "gzip",
                               "-o", str(out)])
    assert res.exit_code != 0
    assert "already exists" in res.output
    res = runner.invoke(main, ["compress", str(sample), "--codec", "gzip",
                               "-o", str(out), "--force"])
    assert res.exit_code == 0


def test_cli_compress_auto_explain(runner, sample):
    res = runner.invoke(main, ["compress", str(sample), "--mode", "auto",
                               "--explain", "--force"])
    assert res.exit_code == 0
    assert "reasons" in res.output
    assert "codec:" in res.output


def test_cli_missing_file(runner):
    res = runner.invoke(main, ["compress", "does_not_exist_xyz.bin"])
    assert res.exit_code != 0


def test_cli_train_dict_and_use(runner, tmp_path, sample):
    samples = []
    for i in range(8):
        sp = tmp_path / f"s{i}.log"
        sp.write_bytes((f"common log prefix {i} " * 800).encode())
        samples.append(sp)
    dp = tmp_path / "m.dict"
    res = runner.invoke(main, ["train-dict", "--glob", str(tmp_path / "s*.log"),
                               "-o", str(dp), "--dict-size", "8192"])
    assert res.exit_code == 0, res.output
    assert dp.is_file()

    res = runner.invoke(main, ["compress", str(sample), "--codec", "zstd",
                               "-D", str(dp), "--force"])
    assert res.exit_code == 0, res.output


def test_cli_archive_extract(runner, tmp_path):
    d = tmp_path / "tree"
    (d / "sub").mkdir(parents=True)
    (d / "sub" / "f.txt").write_text("data " * 1000)
    (d / "empty").mkdir()
    arc = tmp_path / "tree.tar.zst"
    res = runner.invoke(main, ["archive", str(d), "-o", str(arc)])
    assert res.exit_code == 0, res.output
    dest = tmp_path / "out_tree"
    res = runner.invoke(main, ["extract", str(arc), str(dest)])
    assert res.exit_code == 0, res.output
    assert (dest / "sub" / "f.txt").read_text() == "data " * 1000
    assert (dest / "empty").is_dir()


def test_cli_info(runner, sample, tmp_path):
    res = runner.invoke(main, ["compress", str(sample), "--codec", "gzip",
                               "--force"])
    assert res.exit_code == 0, res.output
    gz = tmp_path / "cli_test.txt.gz"
    res = runner.invoke(main, ["info", str(gz)])
    assert res.exit_code == 0
    assert "entropy" in res.output


def test_cli_ndjson_check(runner, tmp_path):
    good = tmp_path / "g.ndjson"
    good.write_text('{"a":1}\n{"b":2}\n')
    res = runner.invoke(main, ["ndjson-check", str(good)])
    assert res.exit_code == 0
    bad = tmp_path / "b.ndjson"
    bad.write_text('{"a":1}\nbroken\n')
    res = runner.invoke(main, ["ndjson-check", str(bad)])
    assert res.exit_code != 0


def test_cli_benchmark_smoke(runner):
    res = runner.invoke(main, ["benchmark", "--size-mb", "0.5",
                               "--iterations", "1", "--datasets", "text"])
    assert res.exit_code == 0, res.output
    assert "gzip" in res.output and "zstd" in res.output
