# Security & reliability

## Data safety

- **Never deletes originals.** Compression and decompression only create new
  files.
- **Overwrite protection.** Existing outputs raise `OutputExistsError`
  unless `force=True` / `--force` is passed explicitly.
- **Atomic writes.** All outputs are written to a temp file in the same
  directory and `os.replace`d into place — a crash never leaves a truncated
  file masquerading as valid output. Temp files are cleaned up on failure.
- **No untrusted execution.** dfc never executes file contents; codecs are
  deterministic parsers.

## Archive extraction

- Python ≥3.12: `tarfile.extractall(..., filter="data")` rejects absolute
  paths, `..` traversal, device files, and unsafe links.
- Older Pythons: manual per-member validation of resolved paths and link
  targets before extraction.
- Tested against a crafted `../escape.txt` tar (see
  `tests/test_archive_ndjson.py::test_archive_path_traversal_blocked`).

## Integrity

- SHA-256 of original and compressed data recorded in `.dfc.json`.
- `verify_file` re-hashes the compressed file, checks codec identity and
  size, and optionally performs a full decompress + SHA-256 round-trip.
- Corrupted or truncated compressed files fail verification.
- Dictionary files are validated by magic (`0xEC30A437`) and parse check;
  manifest `dictionary_sha256` prevents silent use of an incompatible dict.

## Resource limits

- Streaming I/O everywhere: files are processed in `chunk_size` blocks
  (default 1 MiB); whole files are never loaded into memory except:
  - dictionary training samples (each capped at 1 MiB),
  - archive extraction, which decompresses to a temp tar on disk first.
- zstd parallel frames bound memory to `workers × chunk_size` compressed
  buffers.
- NDJSON validation caps line length at 64 MiB and reports at most 5 errors.

## Error handling

Typed exception hierarchy in `dfc.errors`; CLI maps all failures to exit
code 1 with a single `error:` line on stderr. Codec-level exceptions
(zlib/bz2/lzma/zstd/brotli) propagate with context.
