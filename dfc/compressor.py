"""Compression orchestration: detect → select → compress → manifest."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Optional

from dfc.codecs import get_codec, identify_codec
from dfc.detection import detect_file
from dfc.dictionary import dict_bytes, dict_sha256, load_dict
from dfc.errors import CodecError, DfcError
from dfc.io_utils import CHUNK_SIZE, atomic_output, sha256_file, unique_output_path
from dfc.manifest import Manifest, write_manifest
from dfc.parallel import PARALLEL_THRESHOLD, compress_zstd_parallel
from dfc.strategies import MODES, select_strategy


class _CountingReader:
    """File-like wrapper reporting bytes-read progress to ``cb(done, total)``."""

    def __init__(self, f, total: int, cb) -> None:
        self._f = f
        self._total = total
        self._done = 0
        self._cb = cb

    def read(self, n: int = -1):
        data = self._f.read(n)
        if data:
            self._done += len(data)
            try:
                self._cb(self._done, self._total)
            except Exception:
                pass
        return data

    def __getattr__(self, name):
        return getattr(self._f, name)


def _report_to_dict(report) -> dict:
    """JSON-serializable detection summary for API results."""
    from dataclasses import asdict

    d = asdict(report)
    d["explain"] = report.explain()
    return d


def _progress_printer(total: int):
    """Return a simple stderr progress callback (no tqdm dependency)."""
    last = [-1]

    def cb(done: int, _total: int) -> None:
        pct = int(done * 100 / total) if total else 100
        if pct >= last[0] + 10 or pct == 100:
            last[0] = pct
            print(f"\r  compressing... {pct}%", end="", file=__import__("sys").stderr)
            if pct == 100:
                print(file=__import__("sys").stderr)

    return cb


def compress_file(
    path: str | os.PathLike,
    mode: str = "auto",
    codec: Optional[str] = None,
    output: Optional[str | os.PathLike] = None,
    dictionary: Optional[str | os.PathLike] = None,
    chunk_size: int = CHUNK_SIZE,
    workers: int = 1,
    force: bool = False,
    progress: bool = False,
    skip_verify: bool = False,
    progress_cb=None,
) -> dict:
    """Compress ``path`` and return a result dict.

    Keys: output, manifest, codec, level, mode, original_size,
    compressed_size, ratio, sha256, elapsed, reasons, warnings.
    """
    src = Path(path)
    if mode not in MODES:
        raise ValueError(f"unknown mode '{mode}' (supported: {', '.join(MODES)})")
    if mode == "archive":
        from dfc.archive import archive_path

        return archive_path(src, output=output, force=force,
                            progress=progress)
    if not src.is_file():
        raise DfcError(f"not a file: {src}")

    report = detect_file(src)
    strategy = select_strategy(report, mode=mode, codec_override=codec)
    codec_obj = get_codec(strategy.codec)

    ndjson_report = None
    if mode == "ndjson":
        from dfc.ndjson import validate_ndjson

        ndjson_report = validate_ndjson(src)
        if not ndjson_report["ok"]:
            strategy.reasons.append(
                "ndjson validation found malformed JSON records (see warnings)"
            )

    dict_data = None
    dict_meta = None
    if dictionary is not None:
        if not codec_obj.supports_dict:
            raise CodecError(
                f"codec '{strategy.codec}' does not support dictionaries; "
                "use zstd for dictionary compression"
            )
        dict_data = load_dict(dictionary)
        dict_meta = {"dictionary_sha256": dict_sha256(dict_data),
                     "dictionary_size": len(dict_bytes(dict_data))}

    dest = unique_output_path(src, codec_obj.suffix, output)
    dest = Path(dest)

    warnings: list[str] = []
    if report.is_probably_compressed and not report.is_text:
        warnings.append(
            "input appears already compressed; expect little or negative gain"
        )
    if ndjson_report is not None and not ndjson_report["ok"]:
        warnings.append(
            f"ndjson validation: {len(ndjson_report['errors'])} malformed record(s); "
            "first at line "
            f"{ndjson_report['errors'][0]['line']} - compressed anyway (record "
            "boundaries preserved byte-for-byte)"
        )

    t0 = time.perf_counter()
    original_sha = sha256_file(src)
    parallel_used = False
    parallel_frames = 0

    with atomic_output(dest, force=force) as dst:
        use_parallel = (
            strategy.codec == "zstd"
            and workers > 1
            and src.stat().st_size >= PARALLEL_THRESHOLD
            and dict_data is None
        )
        if use_parallel:
            parallel_used = True
            # chunk size: at least 4 chunks per worker, min 1 MiB
            eff_chunk = max(chunk_size, 1024 * 1024)
            n_chunks = (src.stat().st_size + eff_chunk - 1) // eff_chunk
            parallel_frames = n_chunks
            compress_zstd_parallel(
                src, dst, level=strategy.level, chunk_size=eff_chunk,
                workers=workers, dict_data=dict_data,
                progress=progress_cb or (_progress_printer(src.stat().st_size)
                                         if progress else None),
            )
        else:
            cb = progress_cb
            if cb is None and progress:
                cb = _progress_printer(src.stat().st_size)
            with open(src, "rb") as raw:
                inf = _CountingReader(raw, src.stat().st_size, cb) if cb else raw
                codec_obj.compress_stream(
                    inf, dst, level=strategy.level, chunk_size=chunk_size,
                    dict_data=dict_data,
                )
    elapsed = time.perf_counter() - t0

    compressed_size = dest.stat().st_size
    original_size = src.stat().st_size
    ratio = (compressed_size / original_size) if original_size else 0.0
    comp_sha = sha256_file(dest)

    manifest = Manifest(
        codec=strategy.codec,
        level=strategy.level,
        mode=mode,
        original_name=src.name,
        original_size=original_size,
        compressed_size=compressed_size,
        compression_ratio=round(ratio, 6),
        original_sha256=original_sha,
        compressed_sha256=comp_sha,
        parallel_workers=workers if parallel_used else 1,
        parallel_frames=parallel_frames,
        extra={"detection": {
            "entropy": round(report.entropy, 4),
            "text_ratio": round(report.text_ratio, 4),
            "is_text": report.is_text,
            "is_probably_compressed": report.is_probably_compressed,
            "mime_type": report.mime_type,
        }},
        **(dict_meta or {}),
    )
    manifest_path = write_manifest(manifest, dest)

    if not skip_verify:
        _roundtrip_check(dest, codec_obj.name, dict_data)

    return {
        "output": str(dest),
        "manifest": str(manifest_path),
        "codec": strategy.codec,
        "level": strategy.level,
        "mode": mode,
        "original_size": original_size,
        "compressed_size": compressed_size,
        "ratio": round(ratio, 6),
        "sha256": comp_sha,
        "elapsed": round(elapsed, 4),
        "reasons": strategy.reasons + report.reasons,
        "warnings": warnings,
        "detection": _report_to_dict(report),
        "parallel": parallel_used,
        "dictionary": dictionary,
        "ndjson": ndjson_report,
    }


def _roundtrip_check(dest: Path, codec_name: str, dict_data) -> None:
    """Quick decompress-to-null sanity check on the produced file."""
    import io

    codec_obj = get_codec(codec_name)
    with open(dest, "rb") as f:
        # stream through decompressor discarding output (bounded by chunk reads)
        class _Null(io.RawIOBase):
            def writable(self):
                return True

            def write(self, b):
                return len(b)

        codec_obj.decompress_stream(f, _Null(), dict_data=dict_data)
