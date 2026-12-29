"""Content detection: magic bytes, MIME hints, entropy, text ratio.

Produces an explainable ``DetectionReport`` used by the strategy selector.
"""

from __future__ import annotations

import math
import mimetypes
import os
from dataclasses import dataclass, field
from pathlib import Path

from dfc.errors import DfcError

# (magic, offset, codec_name) - codec_name is a dfc codec id or None.
MAGIC_SIGNATURES: list[tuple[bytes, int, str | None]] = [
    (b"\x1f\x8b", 0, "gzip"),
    (b"BZh", 0, "bz2"),
    (b"\xfd7zXZ\x00", 0, "lzma"),
    (b"\x28\xb5\x2f\xfd", 0, "zstd"),
    (b"BZ", 0, "brotli"),  # brotli has no magic; "BZ" is a weak hint only
    (b"PK\x03\x04", 0, "zip"),
    (b"Rar!", 0, "rar"),
    (b"7z\xbc\xaf\x27\x1c", 0, "7z"),
    (b"\x89PNG\r\n\x1a\n", 0, "png"),
    (b"\xff\xd8\xff", 0, "jpeg"),
    (b"GIF8", 0, "gif"),
    (b"%PDF", 0, "pdf"),
    (b"\x7fELF", 0, "elf"),
    (b"MZ", 0, "pe"),
    (b"ustar", 257, "tar"),
    (b"{\"", 0, None),  # possible JSON - handled by text analysis
]

# Extensions that indicate already-compressed or binary media.
COMPRESSED_EXTENSIONS = {
    ".gz", ".bz2", ".xz", ".zst", ".br", ".zip", ".7z", ".rar",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp3", ".mp4", ".avi",
    ".mov", ".mkv", ".woff", ".woff2", ".pdf", ".epub", ".docx",
    ".xlsx", ".pptx", ".jar", ".so", ".dll", ".exe", ".bin",
}

TEXT_EXTENSIONS = {
    ".txt", ".log", ".csv", ".tsv", ".json", ".jsonl", ".ndjson",
    ".xml", ".html", ".htm", ".css", ".js", ".ts", ".py", ".java",
    ".c", ".cpp", ".h", ".hpp", ".rs", ".go", ".rb", ".php", ".md",
    ".rst", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sql", ".sh",
    ".bat", ".ps1", ".sql", ".svg",
}


@dataclass
class DetectionReport:
    """Explainable detection results for a single file."""

    path: str
    size: int
    mime_type: str | None
    magic_codec: str | None          # codec implied by magic bytes, if any
    extension: str
    entropy: float                   # Shannon entropy in bits/byte
    text_ratio: float                # fraction of printable/text bytes
    is_text: bool
    is_probably_compressed: bool
    reasons: list[str] = field(default_factory=list)

    def explain(self) -> str:
        return "; ".join(self.reasons) if self.reasons else "no reasons recorded"


def _sample_bytes(path: Path, sample_size: int = 256 * 1024) -> bytes:
    with open(path, "rb") as f:
        return f.read(sample_size)


def shannon_entropy(data: bytes) -> float:
    """Shannon entropy (bits per byte) of ``data``. Empty input -> 0.0."""
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    ent = 0.0
    for c in counts:
        if c:
            p = c / n
            ent -= p * math.log2(p)
    return ent


def text_ratio(data: bytes) -> float:
    """Fraction of bytes that look like text (printable, whitespace, utf-8-safe)."""
    if not data:
        return 0.0
    texty = 0
    for b in data:
        if b in (9, 10, 13) or 32 <= b < 127 or b >= 128:
            texty += 1
    return texty / len(data)


def _magic_codec(sample: bytes) -> str | None:
    for magic, offset, codec in MAGIC_SIGNATURES:
        if sample[offset : offset + len(magic)] == magic:
            if codec in ("zip", "rar", "7z", "png", "jpeg", "gif", "pdf",
                         "elf", "pe", "tar"):
                return "compressed-binary"
            return codec
    return None


def _is_valid_utf8_prefix(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        # tolerate truncation at sample boundary
        for cut in range(1, 5):
            try:
                data[: len(data) - cut].decode("utf-8")
                return True
            except UnicodeDecodeError:
                continue
    return False


def detect_file(path: str | os.PathLike, sample_size: int = 256 * 1024) -> DetectionReport:
    """Analyse a file and return an explainable DetectionReport."""
    p = Path(path)
    if p.is_dir():
        raise DfcError(f"not a file: {p}")
    size = p.stat().st_size
    sample = _sample_bytes(p, min(sample_size, max(size, 1))) if size else b""
    ext = p.suffix.lower()

    mime, _ = mimetypes.guess_type(p.name)
    magic = _magic_codec(sample)
    entropy = shannon_entropy(sample)
    ratio = text_ratio(sample)
    utf8 = _is_valid_utf8_prefix(sample)

    reasons: list[str] = []
    if size == 0:
        reasons.append("empty file")
        is_text = True
    else:
        is_text = utf8 and ratio > 0.85 and entropy < 7.2
        if is_text:
            reasons.append(
                f"text-like content (text_ratio={ratio:.2f}, entropy={entropy:.2f} bits/byte, valid UTF-8)"
            )
        else:
            reasons.append(
                f"binary-like content (text_ratio={ratio:.2f}, entropy={entropy:.2f} bits/byte)"
            )

    if magic:
        reasons.append(f"magic bytes match '{magic}'")
    if ext in COMPRESSED_EXTENSIONS:
        reasons.append(f"extension '{ext}' indicates already-compressed/binary data")
    if ext in TEXT_EXTENSIONS:
        reasons.append(f"extension '{ext}' indicates text data")
    if mime:
        reasons.append(f"MIME type guess: {mime}")

    is_compressed = magic == "compressed-binary" or ext in COMPRESSED_EXTENSIONS
    if is_compressed and not is_text:
        reasons.append("content appears already compressed - recompression unlikely to help")

    return DetectionReport(
        path=str(p),
        size=size,
        mime_type=mime,
        magic_codec=magic,
        extension=ext,
        entropy=entropy,
        text_ratio=ratio,
        is_text=is_text,
        is_probably_compressed=is_compressed,
        reasons=reasons,
    )
