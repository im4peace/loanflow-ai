"""Minimal, defensive PDF text extraction and a tiny PDF generator for synthetic documents.

SCOPE: this reads the restricted subset that the generator writes and that simple text PDFs use:
uncompressed or Flate-compressed content streams drawing text with Tj/TJ/Td/T*. It does NOT support
encrypted files, embedded/CID fonts, scanned images (no OCR) or object streams. Unsupported or
suspicious input is rejected, never guessed at. It is not a general-purpose PDF parser.
"""

import re
import zlib
from dataclasses import dataclass

from loanflow.documents.errors import (
    DocumentLimitError,
    MalformedDocumentError,
    UnsafeDocumentError,
)
from loanflow.documents.limits import DocumentLimits

# Features that make a PDF active or opaque: refuse rather than interpret.
_UNSAFE = (b"/Encrypt", b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/OpenAction",
           b"/AA", b"/RichMedia", b"/XFA", b"/SubmitForm", b"/GoToR", b"/URI")  # fmt: skip
_OBJ = re.compile(rb"(\d+)\s+(\d+)\s+obj(.*?)endobj", re.DOTALL)
_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_CONTENTS = re.compile(rb"/Contents\s+(\d+)\s+\d+\s+R")
_TOKEN = re.compile(
    rb"\((?P<s>(?:\\.|[^\\()])*)\)\s*(?:Tj|')|\[(?P<a>.*?)\]\s*TJ|(?P<nl>T\*|[-\d.]+\s+[-\d.]+\s+T[dD])",
    re.DOTALL,
)
_ARR_STR = re.compile(rb"\((?:\\.|[^\\()])*\)", re.DOTALL)
_ESC = {
    b"n": b"\n",
    b"r": b"\r",
    b"t": b"\t",
    b"b": b"\b",
    b"f": b"\f",
    b"(": b"(",
    b")": b")",
    b"\\": b"\\",
}


@dataclass(frozen=True)
class ExtractedPdf:
    page_count: int
    pages: list[list[str]]  # lines of text per page

    @property
    def text(self) -> str:
        return "\n".join(line for page in self.pages for line in page)


def _unescape(raw: bytes) -> str:
    out, i = bytearray(), 0
    while i < len(raw):
        c = raw[i : i + 1]
        if c != b"\\":
            out += c
            i += 1
            continue
        nxt = raw[i + 1 : i + 2]
        if nxt in _ESC:
            out += _ESC[nxt]
            i += 2
        elif nxt.isdigit():
            j = i + 1
            while j < len(raw) and j < i + 4 and raw[j : j + 1].isdigit():
                j += 1
            out.append(int(raw[i + 1 : j], 8) & 0xFF)
            i = j
        else:
            i += 1
    # Simple-font PDFs are Latin-1; the synthetic generator writes UTF-8 for text Latin-1 lacks.
    # Valid UTF-8 is read as UTF-8, anything else as Latin-1 (unchanged behaviour).
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return out.decode("latin-1")


def _decode_stream(obj: bytes, limits: DocumentLimits) -> bytes:
    m = _STREAM.search(obj)
    if not m:
        return b""
    body = m.group(1)
    if b"/FlateDecode" in obj[: m.start()]:
        d = zlib.decompressobj()
        try:
            data = d.decompress(body, limits.max_decompressed_bytes)
        except zlib.error as exc:
            raise MalformedDocumentError("corrupt compressed stream") from exc
        if d.unconsumed_tail:
            raise DocumentLimitError("decompressed content exceeds the size limit")
        return data
    if b"/Filter" in obj[: m.start()]:
        raise MalformedDocumentError("unsupported stream filter")
    return body


def _lines(content: bytes) -> list[str]:
    lines, cur = [], []
    for m in _TOKEN.finditer(content):
        if m.group("nl") is not None:
            lines.append("".join(cur))
            cur = []
        elif m.group("s") is not None:
            cur.append(_unescape(m.group("s")))
        else:
            cur.append("".join(_unescape(x[1:-1]) for x in _ARR_STR.findall(m.group("a"))))
    lines.append("".join(cur))
    return [ln.strip() for ln in lines if ln.strip()]


def extract_pdf_text(data: bytes, limits: DocumentLimits | None = None) -> ExtractedPdf:
    limits = limits or DocumentLimits()
    if len(data) > limits.max_bytes:
        raise DocumentLimitError("file exceeds size limit")
    if not data.startswith(b"%PDF-"):
        raise MalformedDocumentError("missing PDF header")
    if b"%%EOF" not in data[-2048:]:
        raise MalformedDocumentError("missing end-of-file marker (truncated or corrupt)")
    for marker in _UNSAFE:
        if marker in data:
            raise UnsafeDocumentError(f"document uses unsupported/active feature {marker.decode()}")
    objs = {int(m.group(1)): m.group(3) for m in _OBJ.finditer(data)}
    if not objs:
        raise MalformedDocumentError("no PDF objects found")
    page_objs = [(n, o) for n, o in sorted(objs.items()) if _PAGE.search(o)]
    if not page_objs:
        raise MalformedDocumentError("no pages found")
    if len(page_objs) > limits.max_pages:
        raise DocumentLimitError(
            f"document has {len(page_objs)} pages; limit is {limits.max_pages}"
        )
    pages, total = [], 0
    for _, page in page_objs:
        m = _CONTENTS.search(page)
        if not m or int(m.group(1)) not in objs:
            raise MalformedDocumentError("page without readable content")
        lines = _lines(_decode_stream(objs[int(m.group(1))], limits))
        total += sum(len(ln) for ln in lines)
        if total > limits.max_text_chars:
            raise DocumentLimitError(f"extracted text exceeds {limits.max_text_chars} characters")
        pages.append(lines)
    return ExtractedPdf(page_count=len(pages), pages=pages)


# ---------------------------------------------------------------- generator (synthetic only)
def _esc(text: str) -> bytes:
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        raw = text.encode(
            "utf-8"
        )  # synthetic-generator convention for non-Latin-1 text; extract mirrors it
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def make_pdf(lines: list[str], *, compress: bool = False, lines_per_page: int = 40) -> bytes:
    """Build a small text PDF (synthetic documents and tests only)."""
    chunks = [
        lines[i : i + lines_per_page] for i in range(0, max(len(lines), 1), lines_per_page)
    ] or [[]]
    objects: list[bytes] = []
    n_pages = len(chunks)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, chunk in enumerate(chunks):
        cno = 4 + 2 * i
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {cno} 0 R "
            f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 "
            f"/BaseFont /Helvetica >> >> >> >>".encode()
        )
        body = (
            b"BT /F1 10 Tf 50 800 Td 14 TL\n"
            + b"".join(b"(" + _esc(ln) + b") Tj T*\n" for ln in chunk)
            + b"ET"
        )
        if compress:
            z = zlib.compress(body)
            objects.append(
                f"<< /Length {len(z)} /Filter /FlateDecode >>\nstream\n".encode()
                + z
                + b"\nendstream"
            )
        else:
            objects.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)
