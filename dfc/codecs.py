"""Uniform codec interface and implementations.

Supported codecs: gzip, bz2, lzma (xz), zstd (zstandard), brotli.

Each codec exposes:
  - ``compress_stream(src, dst, level, chunk_size, dict_data)``
  - ``decompress_stream(src, dst, dict_data)``
  - ``magic`` - byte prefix used to identify the format on decompress
  - ``suffix`` - output file suffix
  - ``min_level`` / ``max_level`` - accepted compression levels
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import os
from typing import BinaryIO, Optional

from dfc.errors import CodecError
from dfc.io_utils import iter_chunks

try:
    import zstandard as zstd
except ImportError:  # pragma: no cover
    zstd = None

try:
    import brotli
except ImportError:  # pragma: no cover
    brotli = None

CODEC_IDS = ("gzip", "bz2", "lzma", "zstd", "brotli")


class Codec:
    """Base codec descriptor."""

    name: str = ""
    suffix: str = ""
    magic: bytes = b""
    min_level: int = 1
    max_level: int = 9
    supports_dict: bool = False

    def clamp_level(self, level: int) -> int:
        return max(self.min_level, min(self.max_level, level))

    def compress_stream(
        self,
        src: BinaryIO,
        dst: BinaryIO,
        level: int = 6,
        chunk_size: int = 1024 * 1024,
        dict_data: Optional[bytes] = None,
        workers: int = 1,
    ) -> None:
        raise NotImplementedError

    def decompress_stream(
        self,
        src: BinaryIO,
        dst: BinaryIO,
        dict_data: Optional[bytes] = None,
        chunk_size: int = 1024 * 1024,
    ) -> None:
        raise NotImplementedError


class GzipCodec(Codec):
    name = "gzip"
    suffix = ".gz"
    magic = b"\x1f\x8b"
    min_level, max_level = 0, 9

    def compress_stream(self, src, dst, level=6, chunk_size=1024 * 1024,
                        dict_data=None, workers=1) -> None:
        with gzip.GzipFile(fileobj=dst, mode="wb",
                           compresslevel=self.clamp_level(level)) as gz:
            for chunk in iter_chunks(src, chunk_size):
                gz.write(chunk)

    def decompress_stream(self, src, dst, dict_data=None,
                          chunk_size=1024 * 1024) -> None:
        with gzip.GzipFile(fileobj=src, mode="rb") as gz:
            while True:
                buf = gz.read(chunk_size)
                if not buf:
                    break
                dst.write(buf)


class Bz2Codec(Codec):
    name = "bz2"
    suffix = ".bz2"
    magic = b"BZh"
    min_level, max_level = 1, 9

    def compress_stream(self, src, dst, level=6, chunk_size=1024 * 1024,
                        dict_data=None, workers=1) -> None:
        with bz2.BZ2File(dst, "wb", compresslevel=self.clamp_level(level)) as f:
            for chunk in iter_chunks(src, chunk_size):
                f.write(chunk)

    def decompress_stream(self, src, dst, dict_data=None,
                          chunk_size=1024 * 1024) -> None:
        with bz2.BZ2File(src, "rb") as f:
            while True:
                buf = f.read(chunk_size)
                if not buf:
                    break
                dst.write(buf)


class LzmaCodec(Codec):
    name = "lzma"
    suffix = ".xz"
    magic = b"\xfd7zXZ\x00"
    min_level, max_level = 0, 9

    def compress_stream(self, src, dst, level=6, chunk_size=1024 * 1024,
                        dict_data=None, workers=1) -> None:
        preset = self.clamp_level(level)
        with lzma.LZMAFile(dst, "wb", preset=preset) as f:
            for chunk in iter_chunks(src, chunk_size):
                f.write(chunk)

    def decompress_stream(self, src, dst, dict_data=None,
                          chunk_size=1024 * 1024) -> None:
        with lzma.LZMAFile(src, "rb") as f:
            while True:
                buf = f.read(chunk_size)
                if not buf:
                    break
                dst.write(buf)


class ZstdCodec(Codec):
    name = "zstd"
    suffix = ".zst"
    magic = b"\x28\xb5\x2f\xfd"
    min_level, max_level = 1, 22
    supports_dict = True

    def _require(self):
        if zstd is None:
            raise CodecError("zstandard package is not installed")

    def compress_stream(self, src, dst, level=3, chunk_size=1024 * 1024,
                        dict_data=None, workers=1) -> None:
        self._require()
        cctx = zstd.ZstdCompressor(
            level=self.clamp_level(level),
            dict_data=dict_data,
        )
        with cctx.stream_writer(dst, closefd=False) as w:
            for chunk in iter_chunks(src, chunk_size):
                w.write(chunk)

    def decompress_stream(self, src, dst, dict_data=None,
                          chunk_size=1024 * 1024) -> None:
        self._require()
        # decompressobj exposes .eof / .unused_data, which lets us (a) detect
        # truncated streams that stream_reader silently swallows and (b) walk
        # concatenated frames produced by parallel compression.
        dctx = zstd.ZstdDecompressor(dict_data=dict_data)
        obj = None
        buf = b""
        while True:
            chunk = src.read(chunk_size)
            if chunk:
                buf += chunk
            if not buf:
                break
            if obj is None:
                obj = dctx.decompressobj()
            out = obj.decompress(buf)
            buf = obj.unused_data
            if out:
                dst.write(out)
            if obj.eof:
                tail = obj.flush()
                if tail:
                    dst.write(tail)
                obj = None  # remaining buf bytes start the next frame
        if obj is not None and not obj.eof:
            raise CodecError("truncated zstd stream")


class BrotliCodec(Codec):
    name = "brotli"
    suffix = ".br"
    magic = b""  # brotli stream has no magic prefix - identified by extension/manifest
    min_level, max_level = 0, 11

    def compress_stream(self, src, dst, level=6, chunk_size=1024 * 1024,
                        dict_data=None, workers=1) -> None:
        if brotli is None:
            raise CodecError("brotli package is not installed")
        quality = self.clamp_level(level)
        comp = brotli.Compressor(mode=brotli.MODE_GENERIC, quality=quality, lgwin=22)
        for chunk in iter_chunks(src, chunk_size):
            out = comp.process(chunk)
            if out:
                dst.write(out)
        tail = comp.finish()
        if tail:
            dst.write(tail)

    def decompress_stream(self, src, dst, dict_data=None,
                          chunk_size=1024 * 1024) -> None:
        if brotli is None:
            raise CodecError("brotli package is not installed")
        decomp = brotli.Decompressor()
        finished = False
        while True:
            buf = src.read(chunk_size)
            if not buf:
                break
            out = decomp.process(buf)
            if out:
                dst.write(out)
            if decomp.is_finished():
                finished = True
                break
        if not finished:
            raise CodecError("truncated brotli stream")


_REGISTRY: dict[str, Codec] = {
    c.name: c for c in (GzipCodec(), Bz2Codec(), LzmaCodec(), ZstdCodec(), BrotliCodec())
}

# Extension → codec for decompress-side identification fallback.
EXT_TO_CODEC = {
    ".gz": "gzip", ".gzip": "gzip",
    ".bz2": "bz2",
    ".xz": "lzma",
    ".zst": "zstd", ".zstd": "zstd",
    ".br": "brotli",
}


def get_codec(name: str) -> Codec:
    """Return the Codec for ``name`` or raise CodecError."""
    try:
        return _REGISTRY[name]
    except KeyError:
        raise CodecError(f"unknown codec '{name}' (supported: {', '.join(CODEC_IDS)})")


def identify_codec(path: str | os.PathLike) -> str | None:
    """Identify a compressed file's codec from magic bytes, else extension."""
    fspath = os.fspath(path)
    with open(fspath, "rb") as f:
        head = f.read(4096)
    for name, codec in _REGISTRY.items():
        if codec.magic and head.startswith(codec.magic):
            return name
    suffix = os.path.splitext(fspath)[1].lower()
    return EXT_TO_CODEC.get(suffix)
