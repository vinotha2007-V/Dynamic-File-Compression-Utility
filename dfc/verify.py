"""Verification: manifest consistency, checksums, and round-trip checks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from dfc.codecs import get_codec, identify_codec
from dfc.dictionary import load_dict
from dfc.errors import CodecError, DfcError, ManifestError, VerificationError
from dfc.io_utils import sha256_file
from dfc.manifest import MANIFEST_SUFFIX, Manifest, load_manifest


def _resolve_manifest(path: str | os.PathLike) -> tuple[Manifest, Path]:
    """Accept a manifest path or a compressed-file path; return (manifest, compressed)."""
    p = Path(path)
    if p.suffix == ".json" or p.name.endswith(MANIFEST_SUFFIX):
        manifest = load_manifest(p)
        compressed = Path(str(p)[: -len(MANIFEST_SUFFIX)])
        if not compressed.is_file():
            raise ManifestError(
                f"manifest {p} references missing compressed file {compressed}"
            )
        return manifest, compressed
    if p.is_file():
        mpath = Path(str(p) + MANIFEST_SUFFIX)
        if not mpath.is_file():
            raise ManifestError(f"no manifest found for {p} (expected {mpath.name})")
        return load_manifest(mpath), p
    raise ManifestError(f"cannot resolve manifest for: {p}")


def verify_file(
    path: str | os.PathLike,
    dictionary: Optional[str | os.PathLike] = None,
    roundtrip: bool = True,
) -> dict:
    """Verify a compressed file against its manifest.

    Checks:
      1. compressed file SHA-256 matches manifest.compressed_sha256
      2. codec identification matches manifest.codec
      3. (optional) full decompress + SHA-256 == original_sha256 round-trip

    Returns a report dict; raises VerificationError on any mismatch.
    """
    manifest, compressed = _resolve_manifest(path)
    report: dict = {
        "manifest": str(Path(str(compressed) + MANIFEST_SUFFIX)),
        "compressed": str(compressed),
        "codec": manifest.codec,
        "checks": [],
        "ok": True,
    }

    def check(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            report["ok"] = False
            raise VerificationError(f"{name} failed: {detail}")

    # 1. compressed checksum (skipped for manifests without one, e.g. legacy)
    if manifest.compressed_sha256:
        actual_comp = sha256_file(compressed)
        check(
            "compressed_sha256",
            actual_comp == manifest.compressed_sha256,
            f"expected {manifest.compressed_sha256}, got {actual_comp}",
        )
    else:
        report["checks"].append(
            {"name": "compressed_sha256", "ok": True,
             "detail": "skipped (manifest has no compressed checksum)"}
        )

    # 2. codec identification
    detected = identify_codec(compressed)
    check(
        "codec_match",
        detected == manifest.codec,
        f"manifest says '{manifest.codec}', detected '{detected}'",
    )

    # 3. size sanity
    actual_size = compressed.stat().st_size
    check(
        "compressed_size",
        actual_size == manifest.compressed_size,
        f"expected {manifest.compressed_size}, got {actual_size}",
    )

    # round-trip only makes sense when an original checksum exists
    # (archive manifests store "" because a directory has no single hash)
    if roundtrip and manifest.original_sha256:
        _roundtrip_verify(manifest, compressed, dictionary, check)
    elif roundtrip:
        report["checks"].append(
            {"name": "roundtrip", "ok": True,
             "detail": "skipped (no original checksum in manifest)"}
        )

    return report


def _roundtrip_verify(manifest, compressed, dictionary, check) -> None:
    import hashlib
    import io

    from dfc.dictionary import dict_sha256

    dict_data = None
    if manifest.dictionary_sha256:
        if dictionary is None:
            for cand in (compressed.with_suffix(".dict"),
                         compressed.parent / (compressed.stem + ".dict")):
                if cand.is_file():
                    dictionary = str(cand)
                    break
        if dictionary is None:
            check("roundtrip", False, "dictionary required but not found")
            return
        dict_data = load_dict(dictionary)
        check(
            "dictionary_sha256",
            dict_sha256(dict_data) == manifest.dictionary_sha256,
            "supplied dictionary hash mismatch",
        )

    codec = get_codec(manifest.codec)
    h = hashlib.sha256()
    with open(compressed, "rb") as src:
        try:
            class _Writer(io.RawIOBase):
                def writable(self):
                    return True

                def write(self, b):
                    h.update(b)
                    return len(b)

            codec.decompress_stream(src, _Writer(), dict_data=dict_data)
        except Exception as exc:
            check("roundtrip_decompress", False, f"decompression error: {exc}")
            return

    digest = h.hexdigest()
    check(
        "roundtrip_sha256",
        digest == manifest.original_sha256,
        f"expected {manifest.original_sha256}, got {digest}",
    )
