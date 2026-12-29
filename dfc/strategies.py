"""Strategy selection: map compression modes + detection reports to codecs.

Modes:
  auto      - detector-driven choice, optimized for ratio/speed balance
  fast      - lowest latency (zstd level 1)
  balanced  - good ratio/speed (zstd level 3)
  max       - best ratio (lzma preset 9)
  archive   - handled by archive module (tar + zstd); falls back here to zstd
  ndjson    - JSON-lines aware; uses detector but prefers zstd for text/JSON
"""

from __future__ import annotations

from dataclasses import dataclass

from dfc.codecs import CODEC_IDS
from dfc.detection import DetectionReport

MODES = ("auto", "fast", "balanced", "max", "archive", "ndjson")

# Mode → ordered codec preference (first available wins for auto-like modes).
_MODE_PREFERENCE: dict[str, list[str]] = {
    "auto": ["zstd", "brotli", "lzma", "gzip", "bz2"],
    "fast": ["zstd", "gzip", "brotli", "bz2", "lzma"],
    "balanced": ["zstd", "brotli", "gzip", "lzma", "bz2"],
    "max": ["lzma", "zstd", "brotli", "bz2", "gzip"],
    "archive": ["zstd", "lzma", "brotli", "gzip", "bz2"],
    "ndjson": ["zstd", "gzip", "brotli", "lzma", "bz2"],
}

_MODE_LEVEL: dict[str, int] = {
    "auto": 3,
    "fast": 1,
    "balanced": 3,
    "max": 9,
    "archive": 3,
    "ndjson": 3,
}


@dataclass
class Strategy:
    codec: str
    level: int
    mode: str
    reasons: list[str]

    def explain(self) -> str:
        return "; ".join(self.reasons)


def _codec_available(name: str) -> bool:
    try:
        from dfc.codecs import get_codec

        get_codec(name)
        return True
    except Exception:
        return False


def select_strategy(report: DetectionReport, mode: str = "auto",
                    codec_override: str | None = None) -> Strategy:
    """Choose a codec + level for ``report`` under ``mode``.

    The decision is fully explainable via ``Strategy.reasons``.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode '{mode}' (supported: {', '.join(MODES)})")
    reasons: list[str] = [f"mode={mode}"]

    if codec_override:
        if codec_override not in CODEC_IDS:
            raise ValueError(
                f"unknown codec '{codec_override}' (supported: {', '.join(CODEC_IDS)})"
            )
        reasons.append(f"codec forced by user: {codec_override}")
        codec = codec_override
    else:
        if mode == "ndjson":
            reasons.append("ndjson mode: stream-friendly codec preferred for JSON-lines")
        if report.is_probably_compressed and not report.is_text:
            reasons.append(
                "input appears already compressed; recompression selected anyway "
                "(stored as-is would lose manifest benefits)"
            )
        if report.is_text:
            reasons.append("text-like input favors fast entropy coders (zstd/brotli)")
        elif report.entropy > 7.5:
            reasons.append(
                f"high entropy ({report.entropy:.2f} bits/byte) - little to gain, "
                "fast codec preferred"
            )

        for candidate in _MODE_PREFERENCE[mode]:
            if _codec_available(candidate):
                codec = candidate
                reasons.append(f"selected '{codec}' - first available in {mode} preference order")
                break
        else:  # pragma: no cover
            codec = "gzip"
            reasons.append("fallback to gzip")

    level = _MODE_LEVEL[mode]
    if codec == "lzma" and mode == "max":
        level = 9
        reasons.append("lzma preset 9 for maximum ratio")
    elif codec == "zstd" and mode == "fast":
        level = 1
        reasons.append("zstd level 1 for speed")
    elif codec == "brotli":
        level = min(11, max(4, level + 2))
        reasons.append(f"brotli quality mapped to {level}")

    if report.extension in (".json", ".jsonl", ".ndjson", ".csv", ".log", ".txt"):
        reasons.append(f"extension '{report.extension}' consistent with text pipeline")

    return Strategy(codec=codec, level=level, mode=mode, reasons=reasons)
