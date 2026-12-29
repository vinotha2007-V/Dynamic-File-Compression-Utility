"""Unified decompression for all dfc codecs."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Optional

from dfc.codecs import EXT_TO_CODEC, identify_codec
from dfc.dictionary import load_dict
from dfc.errors import CodecError, DfcError, OutputExistsError
from dfc.io_utils import atomic_output
from dfc.manifest import find_manifest_for, load_manifest


def _default_output(compressed: Path, codec_name: str) -> Path:
    name = compressed.name
    for suffix in (".dfc.json",):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    # strip codec suffix like .gz / .zst / .dfc.json leftovers
    for ext in (".gz", ".gzip", ".bz2", ".xz", ".zst", ".zstd", ".br"):
        if name.lower().endswith(ext):
            name = name[: -len(ext)]
            break
    return compressed.with_name(name)


def decompress_file(
    path: str | os.PathLike,
    output: Optional[str | os.PathLike] = None,
    dictionary: Optional[str | os.PathLike] = None,
    force: bool = False,
    verify: bool = True,
) -> dict:
    """Decompress ``path`` and return a result dict.

    If a ``<path>.dfc.json`` manifest exists, the decompressed output's
    SHA-256 is checked against the recorded ``original_sha256``.
    """
    src = Path(path)
    if not src.is_file():
        raise DfcError(f"not a file: {src}")

    codec_name = identify_codec(src)
    if codec_name is None:
        raise CodecError(
            f"cannot identify codec of {src}; supported extensions: "
            + ", ".join(sorted(EXT_TO_CODEC))
        )
    from dfc.codecs import get_codec

    codec_obj = get_codec(codec_name)

    dict_data = None
    manifest = None
    mpath = find_manifest_for(src)
    if mpath:
        manifest = load_manifest(mpath)
        if manifest.codec != codec_name:
            raise CodecError(
                f"manifest codec '{manifest.codec}' does not match detected "
                f"codec '{codec_name}' for {src}"
            )
        if manifest.dictionary_sha256:
            dict_path = dictionary or _guess_dict_path(src)
            if dict_path is None:
                raise CodecError(
                    "compressed with a dictionary but none supplied; "
                    "pass dictionary=<path>"
                )
            dict_data = load_dict(dict_path)
            from dfc.dictionary import dict_sha256

            if dict_sha256(dict_data) != manifest.dictionary_sha256:
                raise CodecError("supplied dictionary does not match manifest hash")
    elif dictionary is not None:
        dict_data = load_dict(dictionary)

    dest = Path(output) if output is not None else _default_output(src, codec_name)
    if dest.exists() and not force:
        raise OutputExistsError(
            f"output already exists: {dest} (use force=True / --force)"
        )

    t0 = time.perf_counter()
    with atomic_output(dest, force=True) as dst, open(src, "rb") as inf:
        codec_obj.decompress_stream(inf, dst, dict_data=dict_data)
    elapsed = time.perf_counter() - t0

    result = {
        "output": str(dest),
        "codec": codec_name,
        "manifest": str(mpath) if mpath else None,
        "elapsed": round(elapsed, 4),
    }

    if verify and manifest is not None and manifest.original_sha256:
        from dfc.io_utils import sha256_file

        actual = sha256_file(dest)
        result["sha256"] = actual
        result["verified"] = actual == manifest.original_sha256
        if not result["verified"]:
            from dfc.errors import VerificationError

            raise VerificationError(
                f"checksum mismatch for {dest}: expected "
                f"{manifest.original_sha256}, got {actual}"
            )
    return result


def _guess_dict_path(src: Path) -> Optional[str]:
    """Look for a sibling ``<name>.dict`` file."""
    for candidate in (
        src.with_suffix(".dict"),
        src.parent / (src.stem + ".dict"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None
