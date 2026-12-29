# Architecture

`dfc` is organized as a pipeline:

```
Detector → Strategy Selector → Compressor → Verifier → Metadata Manifest
```

## Module map

| Module | Responsibility |
|---|---|
| `dfc/detection.py` | Magic-byte sniffing, MIME guess, Shannon entropy, text ratio → `DetectionReport` with human-readable reasons |
| `dfc/strategies.py` | Maps `(mode, detection)` → `Strategy(codec, level)`; every decision carries `reasons` |
| `dfc/codecs.py` | Uniform streaming codec interface for gzip, bz2, lzma/xz, zstd, brotli |
| `dfc/parallel.py` | zstd multi-frame parallel compression (independent frames, ordered write-back) |
| `dfc/compressor.py` | Orchestrates detect → select → compress → manifest → round-trip sanity check |
| `dfc/decompressor.py` | Codec identification (magic → extension fallback), manifest-aware decompress |
| `dfc/manifest.py` | `.dfc.json` metadata: sizes, ratio, SHA-256s, codec, level, dict hash |
| `dfc/verify.py` | Manifest consistency + checksum + optional decompress-and-hash round-trip |
| `dfc/dictionary.py` | zstd dictionary training, validation, loading, hashing |
| `dfc/archive.py` | TAR + zstd streaming archives with safe extraction (`tarfile` data filter) |
| `dfc/ndjson.py` | NDJSON record validation and streaming line iteration |
| `dfc/io_utils.py` | Chunked streaming, SHA-256, atomic output writes, overwrite protection |
| `dfc/cli.py` | `dfc` command-line interface (click) |
| `dfc/benchmark.py` | Reproducible synthetic-data codec benchmark |

## Data flow

1. **Detect** — `detect_file()` samples up to 256 KiB and reports entropy,
   text ratio, magic codec, extension, and MIME type.
2. **Select** — `select_strategy()` applies the mode's codec preference order
   (`auto`, `fast`, `balanced`, `max`, `archive`, `ndjson`) and level table.
   A `--codec`/`codec=` override bypasses selection but is still recorded.
3. **Compress** — codecs stream in `chunk_size` blocks (default 1 MiB); the
   output is written to a temp file and `os.replace`d into place, so failures
   never leave partial output. For zstd with `workers > 1` and inputs
   ≥ 8 MiB, `compress_zstd_parallel()` emits independent concatenated frames
   compressed by a thread pool; frames are written strictly in input order
   and decode transparently via `stream_reader`.
4. **Manifest** — `<output>.dfc.json` records codec, level, mode, sizes,
   ratio, original/compressed SHA-256, dictionary hash, and detection stats.
5. **Verify** — `compress_file()` runs a decompress-to-null sanity pass;
   `verify_file()` re-checks the compressed SHA-256, codec identity, sizes,
   and optionally performs a full decompress + SHA-256 round-trip.

## Safety properties

- Originals are never deleted or modified.
- Existing outputs are never overwritten without `force`/`--force`
  (`OutputExistsError`).
- Atomic writes via temp-file + `os.replace` in the destination directory.
- Archive extraction uses `tarfile`'s `data` filter (Python ≥3.12) with a
  manual member-validation fallback that rejects `..` traversal, absolute
  paths, and unsafe links.
- Dictionaries are validated by magic bytes (`0xEC30A437`) and parse check;
  manifests record the dictionary SHA-256 so incompatible dicts are rejected.
