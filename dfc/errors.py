"""Exception hierarchy for dfc."""


class DfcError(Exception):
    """Base class for all dfc errors."""


class CodecError(DfcError):
    """Codec-level failure (unsupported codec, corrupt stream, etc.)."""


class ManifestError(DfcError):
    """Manifest missing, malformed, or inconsistent."""


class DictionaryError(DfcError):
    """Dictionary training or loading failure."""


class UnsafeArchiveError(DfcError):
    """Archive extraction attempted a path traversal or unsafe member."""


class OutputExistsError(DfcError):
    """Refusing to overwrite an existing output file."""


class VerificationError(DfcError):
    """Checksum or round-trip verification failed."""
