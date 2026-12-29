# Dynamic File Compression Utility (`dfc`)

A professional, streaming-first file compression tool with **adaptive codec
selection**, **manifest-based integrity verification**, **zstd dictionary
training**, **parallel compression**, **TAR+zstd archives**, and **NDJSON
support** — available as both a CLI (`dfc`) and a Python API.

## Features

- **5 codecs**: gzip, bz2, lzma/xz, zstandard, brotli — all streaming.
- **6 modes**: `auto`, `fast`, `balanced`, `max`, `archive`, `ndjson`.
- **Explainable auto-selection** based on magic bytes, extension, MIME type,
  Shannon entropy, and text ratio (`--explain` shows the reasoning).
- **Parallel zstd** via independent concatenated frames with guaranteed
  output ordering (`-j N`, files ≥ 8 MiB).
- **Dictionary training** for zstd with validation, hashing, and graceful
  missing/incompatible-dictionary errors.
- **`.dfc.json` manifests** recording codec, level, sizes, ratio, and
  SHA-256 checksums of original and compressed data.
- **Verification**: `dfc verify` re-checks checksums, codec identity, and
  performs a full decompress-and-hash round-trip.
- **Safe archives**: `tar + zstd` with traversal-proof extraction
  (`tarfile` data filter), empty-directory preservation.
- **NDJSON mode**: validates record boundaries; bytes always round-trip
  exactly.
- **Safety**: originals never deleted, outputs never overwritten without
  `--force`, atomic temp-file writes, no untrusted code execution.

## Architecture

```
Detector → Strategy Selector → Compressor → Verifier → Metadata Manifest
```

See [docs/architecture.md](docs/architecture.md) for the module map and data
flow, [docs/compression-strategies.md](docs/compression-strategies.md) for
mode/codec selection rules, [docs/security.md](docs/security.md) for the
safety model, and [docs/benchmarking.md](docs/benchmarking.md) for how to
reproduce benchmarks.

## Installation

Requires **Python 3.10+**. Progress reporting is built in (no extra
dependency).

```bash
# Windows / Linux / macOS
git clone <repo-url> && cd "Dynamic File Compression Utility"
pip install -e .
```

Or without installing:

```bash
pip install -r requirements.txt
python -m dfc --help
```

## CLI examples

```bash
dfc compress data.csv --mode auto --explain
dfc compress big.log --codec zstd -j 4 --progress
dfc compress file.txt --mode max
dfc compress events.ndjson --mode ndjson
dfc decompress file.csv.zst
dfc verify file.csv.zst.dfc.json
dfc train-dict --glob "samples/*.log" -o model.dict
dfc compress logs.txt --codec zstd -D model.dict
dfc archive ./project -o project.tar.zst
dfc extract project.tar.zst ./restored
dfc info file.csv.zst
dfc ndjson-check events.ndjson
dfc benchmark --size-mb 8 --iterations 2
```

`dfc compress --help` lists all options. Exit code `0` = success, `1` =
error (message on stderr).

## Python API

```python
from dfc import compress_file, decompress_file, verify_file, train_dictionary

result = compress_file("data.csv", mode="auto")
decompress_file(result["output"], force=True)
verify_file(result["manifest"])

info = train_dictionary(["a.log", "b.log", "c.log", "d.log",
                         "e.log", "f.log", "g.log", "h.log"], "model.dict")
compress_file("app.log", codec="zstd", dictionary="model.dict")
```

`compress_file` returns a dict with `output`, `manifest`, `codec`, `level`,
`mode`, `original_size`, `compressed_size`, `ratio`, `sha256`, `elapsed`,
`reasons`, `warnings`, and `detection`.

## Supported codecs

| Codec | Extension | Levels | Dictionary |
|---|---|---|---|
| gzip | `.gz` | 0–9 | – |
| bz2 | `.bz2` | 1–9 | – |
| lzma (xz) | `.xz` | 0–9 | – |
| zstandard | `.zst` | 1–22 | yes |
| brotli | `.br` | 0–11 | – |

## Web dashboard

A Flask + HTML5/CSS3/JavaScript dashboard (Chart.js, vendored) is included:

```bash
dfc web                 # http://127.0.0.1:5050
```

Features: drag-and-drop upload, automatic or manual codec selection
(gzip, bz2, lzma/xz, zstandard, brotli), compression modes, real-time
progress, size/ratio/time metrics, download of compressed files,
decompression, manifest + SHA-256 verification, codec analytics charts,
persistent SQLite history, and a clearly-labeled synthetic benchmark.
Uploads are size-limited, filename-sanitized, stored under opaque tokens,
and never executed.

## Testing

```bash
pip install -e ".[test]"
pytest            # 110 tests: codecs, modes, manifests, corruption,
                  # dictionaries, archives, traversal safety, parallel
                  # frames, CLI, API, and dashboard endpoints
```

## Benchmark

```bash
dfc benchmark --size-mb 8 --iterations 2          # synthetic seeded data
dfc benchmark --datasets text,jsonl,csv --json    # machine-readable
```

Datasets are synthetic and reproducible — see
[docs/benchmarking.md](docs/benchmarking.md).

## Limitations

- Parallel compression is zstd-only and disabled when a dictionary is used
  (falls back to single-stream).
- Brotli output has no magic bytes; decompression identifies `.br` files by
  extension or manifest.
- Archive mode compresses directories only.
- `max` mode maps to lzma preset 9 — excellent ratio, slow on large files.
- Already-compressed inputs are detected and warned about, but still
  processed (recompression can occasionally help).

## License

MIT
