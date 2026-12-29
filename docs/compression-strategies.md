# Compression strategies

## Modes

| Mode | Codec preference | Level intent |
|---|---|---|
| `auto` | zstd → brotli → lzma → gzip → bz2 | balanced (zstd 3) |
| `fast` | zstd → gzip → brotli → bz2 → lzma | zstd 1 |
| `balanced` | zstd → brotli → gzip → lzma → bz2 | zstd 3 |
| `max` | lzma → zstd → brotli → bz2 → gzip | lzma preset 9 |
| `archive` | tar + zstd (directory input) | zstd 3 |
| `ndjson` | zstd → gzip → brotli → lzma → bz2 + JSON-lines validation | zstd 3 |

`--codec` overrides selection entirely.

## Detection signals

`detect_file()` samples up to 256 KiB and computes:

- **Magic bytes** — gzip `1f 8b`, bz2 `BZh`, xz `FD 37 7A 58 5A`,
  zstd `28 B5 2F FD`, plus signatures for already-compressed formats
  (zip, 7z, rar, png, jpeg, pdf, tar, …) which mark input as
  "probably compressed".
- **Extension** — `.gz/.zip/.png/...` → probably compressed;
  `.txt/.csv/.json/.log/...` → text hint.
- **MIME type** — via `mimetypes`.
- **Shannon entropy** — bits/byte; >7.5 ≈ incompressible.
- **Text ratio + UTF-8 validity** — fraction of printable bytes.

Every `Strategy` records `reasons`; `dfc compress --explain` and the
result dict's `reasons` field expose the full decision trail.

## Codec notes

- **gzip/bz2/lzma** — stdlib streaming, levels clamped to codec ranges.
- **zstd** — `zstandard` streaming; supports dictionaries; only codec with
  parallel multi-frame mode.
- **brotli** — incremental `Compressor`/`Decompressor`; quality mapped
  into 0–11. Brotli streams have no magic bytes, so decompression relies on
  the `.br` extension or the manifest.

## Parallel zstd frames

For inputs ≥ 8 MiB with `workers > 1` and no dictionary, the input is split
into chunks; each chunk is compressed independently into a complete zstd
frame by a thread pool (the zstd C extension releases the GIL). Frames are
written in input order — output is byte-identical in structure to a
single-frame stream for decompression purposes because
`ZstdDecompressor.stream_reader` decodes concatenated frames transparently.

Parallel + dictionary is intentionally not combined: frames would each need
the dictionary and ordering/dict-id edge cases outweigh the benefit; dfc
falls back to single-stream compression in that case.
