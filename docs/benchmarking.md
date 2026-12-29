# Benchmarking

`dfc.benchmark` compares gzip, bz2, lzma, zstd, and brotli on **synthetic,
seeded, reproducible** datasets. Results are labelled synthetic — they
measure relative codec behavior, not your data.

## Run

```bash
# CLI
dfc benchmark --size-mb 8 --iterations 2
dfc benchmark --size-mb 4 --datasets text,jsonl,csv --json

# Module
python -m dfc.benchmark --size-mb 8 --iterations 2
```

## Datasets

| Name | Content |
|---|---|
| `text` | repeated English-word lines (highly compressible) |
| `jsonl` | newline-delimited JSON records |
| `csv` | CSV rows with names/emails/scores |
| `binary` | repeated 4 KiB blocks + noise (semi-compressible) |
| `random` | `random.randbytes` (incompressible — measures overhead) |

## Metrics

Per codec × dataset: compressed size, ratio, compress time, decompress
time, compress throughput (MiB/s). Each measurement is the best of
`--iterations` runs.

## Notes

- Levels are fixed per codec for fairness (`BENCH_LEVELS` in
  `dfc/benchmark.py`): gzip 6, bz2 6, lzma 6, zstd 3, brotli 6-equivalent.
- Throughput on small inputs is dominated by startup cost; use `--size-mb`
  ≥ 4 for meaningful numbers.
- Parallel zstd frames are not benchmarked here; use `dfc compress -j N`
  on real files for that.
