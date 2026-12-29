"""dfc command-line interface."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from dfc import __version__
from dfc.errors import DfcError

MODES = ["auto", "fast", "balanced", "max", "archive", "ndjson"]
CODECS = ["gzip", "bz2", "lzma", "zstd", "brotli"]


def _fail(exc: Exception) -> None:
    click.echo(f"error: {exc}", err=True)
    sys.exit(1)


def _print_result(res: dict) -> None:
    click.echo(f"  codec:      {res['codec']} (level {res.get('level', '-')}, mode {res['mode']})")
    click.echo(f"  output:     {res['output']}")
    if res.get("manifest"):
        click.echo(f"  manifest:   {res['manifest']}")
    if "original_size" in res:
        click.echo(
            f"  size:       {res['original_size']} -> {res['compressed_size']} bytes "
            f"(ratio {res['ratio']:.3f})"
        )
    if res.get("elapsed") is not None:
        click.echo(f"  time:       {res['elapsed']:.3f}s")
    if res.get("parallel"):
        click.echo("  parallel:   zstd multi-frame")
    if res.get("dictionary"):
        click.echo(f"  dictionary: {res['dictionary']}")
    for w in res.get("warnings", []):
        click.echo(f"  warning:    {w}", err=True)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="dfc")
def main() -> None:
    """dfc - Dynamic File Compression Utility.

    Adaptive multi-codec compression (gzip, bz2, lzma/xz, zstandard, brotli)
    with streaming I/O, manifests, verification, dictionaries, and archives.
    """


@main.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--mode", type=click.Choice(MODES), default="auto",
              help="Compression strategy mode.")
@click.option("--codec", type=click.Choice(CODECS), default=None,
              help="Force a specific codec (overrides auto selection).")
@click.option("--output", "-o", type=click.Path(dir_okay=False), default=None,
              help="Output file path.")
@click.option("--dictionary", "-D", type=click.Path(exists=True, dir_okay=False),
              default=None, help="Zstandard dictionary file (.dict).")
@click.option("--chunk-size", type=int, default=1024 * 1024,
              help="Streaming chunk size in bytes.")
@click.option("--workers", "-j", type=int, default=1,
              help="Parallel workers for zstd multi-frame compression.")
@click.option("--force", is_flag=True, help="Overwrite existing output.")
@click.option("--progress", is_flag=True, help="Show progress.")
@click.option("--no-verify", is_flag=True, help="Skip round-trip sanity check.")
@click.option("--explain", is_flag=True, help="Print selection reasoning.")
def compress(path, mode, codec, output, dictionary, chunk_size, workers,
             force, progress, no_verify, explain):
    """Compress FILE using the selected strategy."""
    from dfc.compressor import compress_file

    try:
        res = compress_file(
            path, mode=mode, codec=codec, output=output,
            dictionary=dictionary, chunk_size=chunk_size, workers=workers,
            force=force, progress=progress, skip_verify=no_verify,
        )
    except DfcError as exc:
        _fail(exc)
    except Exception as exc:  # codec-level errors
        _fail(exc)
    _print_result(res)
    if explain:
        click.echo("  reasons:")
        for r in res.get("reasons", []):
            click.echo(f"    - {r}")


@main.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--output", "-o", type=click.Path(dir_okay=False), default=None)
@click.option("--dictionary", "-D", type=click.Path(exists=True, dir_okay=False),
              default=None)
@click.option("--force", is_flag=True)
@click.option("--no-verify", is_flag=True,
              help="Skip manifest checksum verification.")
def decompress(path, output, dictionary, force, no_verify):
    """Decompress a .gz/.bz2/.xz/.zst/.br file (manifest-aware)."""
    from dfc.decompressor import decompress_file

    try:
        res = decompress_file(path, output=output, dictionary=dictionary,
                              force=force, verify=not no_verify)
    except DfcError as exc:
        _fail(exc)
    except Exception as exc:
        _fail(exc)
    click.echo(f"  codec:    {res['codec']}")
    click.echo(f"  output:   {res['output']}")
    click.echo(f"  time:     {res['elapsed']:.3f}s")
    if res.get("verified") is not None:
        click.echo(f"  verified: {'yes' if res['verified'] else 'NO'}")


@main.command()
@click.argument("target", type=click.Path(exists=True))
@click.option("--dictionary", "-D", type=click.Path(exists=True, dir_okay=False),
              default=None)
@click.option("--no-roundtrip", is_flag=True,
              help="Skip decompress-and-hash round-trip check.")
def verify(target, dictionary, no_roundtrip):
    """Verify TARGET (a .dfc.json manifest or a compressed file)."""
    from dfc.verify import verify_file

    try:
        report = verify_file(target, dictionary=dictionary,
                             roundtrip=not no_roundtrip)
    except DfcError as exc:
        _fail(exc)
    except Exception as exc:
        _fail(exc)
    for c in report["checks"]:
        mark = "ok" if c["ok"] else "FAIL"
        click.echo(f"  [{mark}] {c['name']}: {c['detail']}")
    click.echo("verification: PASSED" if report["ok"] else "verification: FAILED")
    if not report["ok"]:
        sys.exit(1)


@main.command("train-dict")
@click.option("--glob", "glob_pat", required=True,
              help="Glob pattern for sample files, e.g. 'samples/*.log'.")
@click.option("--output", "-o", required=True, help="Output .dict path.")
@click.option("--dict-size", type=int, default=16 * 1024,
              help="Dictionary size in bytes (1024-114688).")
def train_dict(glob_pat, output, dict_size):
    """Train a zstandard dictionary from sample files."""
    from dfc.dictionary import train_dictionary

    import glob as _glob

    files = sorted(Path(p) for p in _glob.glob(glob_pat, recursive=True))
    if not files:
        _fail(DfcError(f"no files matched pattern: {glob_pat}"))
    try:
        info = train_dictionary(files, output, dict_size=dict_size)
    except DfcError as exc:
        _fail(exc)
    click.echo(f"  dictionary: {info['output']}")
    click.echo(f"  size:       {info['dict_size']} bytes")
    click.echo(f"  samples:    {info['sample_count']} files "
               f"({info['sample_bytes']} bytes)")
    click.echo(f"  sha256:     {info['sha256']}")


@main.command()
@click.argument("folder", type=click.Path(exists=True, file_okay=False))
@click.option("--output", "-o", type=click.Path(dir_okay=False), default=None)
@click.option("--level", type=int, default=3)
@click.option("--force", is_flag=True)
def archive(folder, output, level, force):
    """Compress FOLDER into a .tar.zst archive."""
    from dfc.archive import archive_path

    try:
        res = archive_path(folder, output=output, level=level, force=force)
    except DfcError as exc:
        _fail(exc)
    except Exception as exc:
        _fail(exc)
    _print_result(res)


@main.command()
@click.argument("archive_path_arg", type=click.Path(exists=True, dir_okay=False))
@click.argument("dest", type=click.Path(file_okay=False))
@click.option("--force", is_flag=True)
def extract(archive_path_arg, dest, force):
    """Safely extract a .tar.zst archive into DEST."""
    from dfc.archive import extract_archive

    try:
        res = extract_archive(archive_path_arg, dest, force=force)
    except DfcError as exc:
        _fail(exc)
    except Exception as exc:
        _fail(exc)
    click.echo(f"  extracted: {res['files']} files -> {res['output']}")
    click.echo(f"  time:      {res['elapsed']:.3f}s")


@main.command("info")
@click.argument("path", type=click.Path(exists=True))
def info(path):
    """Show detection analysis and manifest info for PATH."""
    from dfc.detection import detect_file
    from dfc.manifest import find_manifest_for, load_manifest

    try:
        report = detect_file(path)
    except DfcError as exc:
        _fail(exc)
    click.echo(f"  path:      {report.path}")
    click.echo(f"  size:      {report.size} bytes")
    click.echo(f"  mime:      {report.mime_type}")
    click.echo(f"  entropy:   {report.entropy:.3f} bits/byte")
    click.echo(f"  text_ratio:{report.text_ratio:.3f}")
    click.echo(f"  is_text:   {report.is_text}")
    click.echo(f"  compressed:{report.is_probably_compressed}")
    click.echo("  reasons:")
    for r in report.reasons:
        click.echo(f"    - {r}")
    m = find_manifest_for(path)
    if m:
        man = load_manifest(m)
        click.echo(f"  manifest:  {m}")
        click.echo(f"  codec:     {man.codec} level {man.level} mode {man.mode}")
        click.echo(f"  ratio:     {man.compression_ratio}")


@main.command("ndjson-check")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
def ndjson_check(path):
    """Validate newline-delimited JSON records in PATH."""
    from dfc.ndjson import validate_ndjson

    res = validate_ndjson(path)
    click.echo(f"  records: {res['records']}")
    if res["ok"]:
        click.echo("  valid NDJSON: yes")
    else:
        for e in res["errors"]:
            click.echo(f"  line {e['line']}: {e['error']}")
        sys.exit(1)


@main.command()
@click.option("--size-mb", type=float, default=8.0)
@click.option("--iterations", type=int, default=2)
@click.option("--json", "as_json", is_flag=True)
@click.option("--datasets", default=None,
              help="comma-separated: text,jsonl,csv,binary,random")
def benchmark(size_mb, iterations, as_json, datasets):
    """Run codec benchmark on synthetic data."""
    from dfc.benchmark import run_benchmark, SYNTHETIC_LABEL

    names = datasets.split(",") if datasets else None
    rows = run_benchmark(size_mb, iterations, names)
    if as_json:
        click.echo(json.dumps({"label": SYNTHETIC_LABEL, "rows": rows}, indent=2))
    else:
        click.echo(f"\n{SYNTHETIC_LABEL}")


@main.command("web")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", type=int, default=5050, show_default=True)
@click.option("--debug", is_flag=True)
def web(host, port, debug):
    """Launch the web dashboard."""
    try:
        from dfc.web.app import create_app
    except ImportError:
        _fail(DfcError("flask is not installed; run: pip install 'dfc[web]'"))
    app = create_app()
    click.echo(f"dfc dashboard -> http://{host}:{port}")
    app.run(host=host, port=port, debug=debug)


def cli():
    main()


if __name__ == "__main__":
    main()
