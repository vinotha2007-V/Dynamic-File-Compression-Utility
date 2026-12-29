"""Reproducible benchmark comparing all dfc codecs.

Datasets are SYNTHETIC and generated deterministically (seeded) so results
are reproducible. They are labelled synthetic in all output.

Usage:
    python -m dfc.benchmark [--size-mb N] [--iterations N]
    dfc benchmark [--size-mb N] [--iterations N]
"""

from __future__ import annotations

import io
import json
import lzma
import gzip
import bz2
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

from dfc.codecs import get_codec, CODEC_IDS

SYNTHETIC_LABEL = "SYNTHETIC DATA (seeded, reproducible)"

WORDS = (
    "the quick brown fox jumps over lazy dog compression ratio throughput "
    "entropy coding dictionary stream archive manifest verification"
).split()


def gen_text(size: int, seed: int = 42) -> bytes:
    rng = random.Random(seed)
    out = []
    n = 0
    while n < size:
        line = " ".join(rng.choice(WORDS) for _ in range(12))
        out.append(line)
        n += len(line) + 1
    return ("\n".join(out)).encode()[:size]


def gen_jsonl(size: int, seed: int = 43) -> bytes:
    rng = random.Random(seed)
    out = []
    n = 0
    while n < size:
        rec = {"id": rng.randint(0, 1_000_000), "ts": 1700000000 + rng.randint(0, 99999),
               "user": f"user{rng.randint(0, 500)}", "event": rng.choice(WORDS),
               "value": round(rng.random() * 1000, 3)}
        line = json.dumps(rec)
        out.append(line)
        n += len(line) + 1
    return ("\n".join(out)).encode()[:size]


def gen_csv(size: int, seed: int = 44) -> bytes:
    rng = random.Random(seed)
    header = "id,name,email,city,score\n"
    rows = []
    n = len(header)
    i = 0
    while n < size:
        row = f"{i},user{i},{rng.choice(WORDS)}{i}@example.com,{rng.choice(WORDS)}{rng.randint(0,99)},{rng.random():.4f}\n"
        rows.append(row)
        n += len(row)
        i += 1
    return (header + "".join(rows)).encode()[:size]


def gen_binary(size: int, seed: int = 45) -> bytes:
    rng = random.Random(seed)
    # semi-compressible: repeated 4KiB blocks with noise
    block = rng.randbytes(4096)
    out = bytearray()
    while len(out) < size:
        out += block
        out += rng.randbytes(64)
    return bytes(out[:size])


def gen_incompressible(size: int, seed: int = 46) -> bytes:
    return random.Random(seed).randbytes(size)


DATASETS = {
    "text": gen_text,
    "jsonl": gen_jsonl,
    "csv": gen_csv,
    "binary": gen_binary,
    "random": gen_incompressible,
}

# level used per codec for a fair "balanced" comparison
BENCH_LEVELS = {"gzip": 6, "bz2": 6, "lzma": 6, "zstd": 3, "brotli": 6}


def _timeit(fn, repeat: int) -> float:
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def run_benchmark(size_mb: float = 8.0, iterations: int = 2,
                  datasets: list[str] | None = None) -> list[dict]:
    """Run the benchmark; returns list of result rows."""
    size = int(size_mb * 1024 * 1024)
    names = datasets or list(DATASETS)
    rows: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="dfc-bench-") as td:
        for ds_name in names:
            data = DATASETS[ds_name](size)
            src = Path(td) / f"bench_{ds_name}.bin"
            src.write_bytes(data)
            orig_size = len(data)
            print(f"\n=== dataset: {ds_name} ({orig_size} bytes) - {SYNTHETIC_LABEL} ===")
            print(f"{'codec':<8} {'csize':>12} {'ratio':>7} {'ctime':>8} "
                  f"{'dtime':>8} {'MB/s':>8}")
            for codec_name in CODEC_IDS:
                codec = get_codec(codec_name)
                level = BENCH_LEVELS[codec_name]
                comp_path = Path(td) / f"bench_{ds_name}.{codec.suffix.lstrip('.')}"
                decomp_path = Path(td) / f"bench_{ds_name}.{codec_name}.out"

                def do_comp():
                    with open(src, "rb") as i, open(comp_path, "wb") as o:
                        codec.compress_stream(i, o, level=level)

                def do_decomp():
                    with open(comp_path, "rb") as i, open(decomp_path, "wb") as o:
                        codec.decompress_stream(i, o)

                try:
                    ctime = _timeit(do_comp, iterations)
                    csize = comp_path.stat().st_size
                    dtime = _timeit(do_decomp, iterations)
                except Exception as exc:
                    print(f"{codec_name:<8} ERROR: {exc}")
                    continue
                ratio = csize / orig_size if orig_size else 0.0
                throughput = (orig_size / ctime) / (1024 * 1024) if ctime else 0
                row = {
                    "dataset": ds_name, "codec": codec_name, "level": level,
                    "original_size": orig_size, "compressed_size": csize,
                    "ratio": round(ratio, 4), "compress_time": round(ctime, 3),
                    "decompress_time": round(dtime, 3),
                    "compress_mbps": round(throughput, 1),
                }
                rows.append(row)
                print(f"{codec_name:<8} {csize:>12} {ratio:>7.3f} {ctime:>8.2f} "
                      f"{dtime:>8.2f} {throughput:>8.1f}")
                comp_path.unlink(missing_ok=True)
                decomp_path.unlink(missing_ok=True)
    return rows


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="dfc codec benchmark (synthetic data)")
    ap.add_argument("--size-mb", type=float, default=8.0)
    ap.add_argument("--iterations", type=int, default=2)
    ap.add_argument("--json", action="store_true", help="emit JSON results")
    ap.add_argument("--datasets", default=None,
                    help="comma-separated subset of: " + ",".join(DATASETS))
    args = ap.parse_args(argv)

    datasets = args.datasets.split(",") if args.datasets else None
    rows = run_benchmark(args.size_mb, args.iterations, datasets)
    if args.json:
        print(json.dumps({"label": SYNTHETIC_LABEL, "rows": rows}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
