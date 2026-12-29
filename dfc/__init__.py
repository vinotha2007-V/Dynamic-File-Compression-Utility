"""Dynamic File Compression Utility (dfc).

Public API::

    from dfc import compress_file, decompress_file, verify_file, train_dictionary
"""

from dfc.compressor import compress_file
from dfc.decompressor import decompress_file
from dfc.dictionary import train_dictionary
from dfc.manifest import Manifest, ManifestError, load_manifest
from dfc.verify import verify_file

__version__ = "1.0.0"

__all__ = [
    "compress_file",
    "decompress_file",
    "verify_file",
    "train_dictionary",
    "Manifest",
    "ManifestError",
    "load_manifest",
]
