import hashlib
import re
from dataclasses import dataclass

from loanflow.documents.errors import (
    FileTooLargeError,
    InvalidFilenameError,
    UnsupportedFileTypeError,
)


@dataclass(frozen=True)
class DocumentLimits:
    max_bytes: int = 1_048_576  # 1 MiB per file
    max_pages: int = 5
    max_text_chars: int = 20_000
    max_decompressed_bytes: int = 2_097_152  # guards against zip bombs
    max_documents: int = 8


_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_SAFE = re.compile(r"[^A-Za-z0-9._-]")


def safe_filename(name: str) -> str:
    """Reduce an untrusted filename to a harmless display label. It is NEVER used as a path:
    documents are stored by id and hash in the database."""
    if not isinstance(name, str) or not name.strip() or "\x00" in name:
        raise InvalidFilenameError("filename is empty or contains control characters")
    base = name.replace("\\", "/").rsplit("/", 1)[-1]  # drop any directory part, either separator
    cleaned = _SAFE.sub("_", base).lstrip(".")
    if not cleaned:
        raise InvalidFilenameError("filename has no usable characters")
    stem, dot, ext = cleaned.rpartition(".")
    if not dot or ext.lower() != "pdf":
        raise UnsupportedFileTypeError("only .pdf files are accepted")
    if stem.strip("_.") == "":
        raise InvalidFilenameError("filename has no usable characters")
    stem = stem[:56] or "document"
    if stem.lower() in _RESERVED:
        stem = f"_{stem}"
    return f"{stem}.pdf"


def validate_upload(filename: str, data: bytes, limits: DocumentLimits) -> tuple[str, str]:
    """Return (safe_name, sha256). Checks name, size and the %PDF magic number."""
    safe = safe_filename(filename)
    if not isinstance(data, bytes | bytearray) or len(data) == 0:
        raise UnsupportedFileTypeError("empty file")
    if len(data) > limits.max_bytes:
        raise FileTooLargeError(f"file exceeds {limits.max_bytes} bytes")
    if not bytes(data[:5]) == b"%PDF-":
        raise UnsupportedFileTypeError("content is not a PDF (bad magic number)")
    return safe, hashlib.sha256(bytes(data)).hexdigest()
