# Usage

## Installation

```bash
pip install -e .          # or: pip install -r requirements.txt
```

Requires Python 3.10+. Optional: `pip install dfc[progress]` for tqdm-based
progress bars (dfc has a built-in fallback reporter).

## CLI

```bash
dfc compress data.csv --mode auto
dfc compress big.log --codec zstd -j 4 --progress
dfc compress file.txt --mode max
dfc compress events.ndjson --mode ndjson
dfc decompress file.csv.zst
dfc verify file.csv.zst.dfc.json
dfc train-dict --glob "samples/*.log" -o model.dict --dict-size 16384
dfc compress logs.txt --codec zstd -D model.dict
dfc archive ./project-folder -o project.tar.zst
dfc extract project.tar.zst ./restored
dfc info file.csv.zst
dfc ndjson-check events.ndjson
dfc benchmark --size-mb 8 --iterations 2
```

### `dfc compress`

| Option | Meaning |
|---|---|
| `--mode` | `auto` (default), `fast`, `balanced`, `max`, `archive`, `ndjson` |
| `--codec` | force `gzip`, `bz2`, `lzma`, `zstd`, or `brotli` |
| `-o/--output` | output path (default `<file>.<codec-ext>`) |
| `-D/--dictionary` | zstd dictionary file |
| `-j/--workers` | parallel zstd frames (zstd only, ≥8 MiB inputs) |
| `--chunk-size` | streaming chunk bytes (default 1 MiB) |
| `--force` | allow overwriting existing output |
| `--explain` | print codec-selection reasoning |
| `--no-verify` | skip decompress sanity check |

Exit codes: `0` success, `1` any `dfc`/codec/verification error.

## Python API

```python
from dfc import compress_file, decompress_file, verify_file, train_dictionary

result = compress_file("data.csv", mode="auto")
# {'output': 'data.csv.zst', 'manifest': 'data.csv.zst.dfc.json',
#  'codec': 'zstd', 'ratio': 0.12, ...}

decompress_file(result["output"], force=True)   # restores data.csv
verify_file(result["manifest"])                 # full checksum round-trip

info = train_dictionary(["s1.log", "s2.log", ...], "model.dict")
compress_file("app.log", codec="zstd", dictionary="model.dict")
```

All functions raise typed exceptions from `dfc.errors`
(`DfcError`, `CodecError`, `ManifestError`, `DictionaryError`,
`UnsafeArchiveError`, `OutputExistsError`, `VerificationError`).

## Manifests

Every compressed file gets `<output>.dfc.json`:

```json
{
  "codec": "zstd", "level": 3, "mode": "auto",
  "original_size": 1048576, "compressed_size": 98304,
  "compression_ratio": 0.09375,
  "original_sha256": "...", "compressed_sha256": "...",
  "dictionary_sha256": null, "parallel_workers": 1
}
```
