"""Decide a file's type from its bytes (magic numbers), cross-checked with its extension."""
from __future__ import annotations

import io
import zipfile
from pathlib import PurePath

from .types import CorruptFileError, FileType, UnsupportedFileError

EXTENSIONS = {
    ".pdf": FileType.PDF, ".jpg": FileType.JPG, ".jpeg": FileType.JPG, ".png": FileType.PNG,
    ".tif": FileType.TIFF, ".tiff": FileType.TIFF, ".xlsx": FileType.XLSX, ".xls": FileType.XLS,
    ".csv": FileType.CSV,
}
FAMILIES = [{FileType.JPG, FileType.PNG, FileType.TIFF}, {FileType.XLSX, FileType.XLS}]


def _sniff(data: bytes, ext_type: FileType | None) -> FileType | None:
    if b"%PDF" in data[:1024]:
        return FileType.PDF
    if data.startswith(b"\xff\xd8\xff"):
        return FileType.JPG
    if data.startswith(b"\x89PNG"):
        return FileType.PNG
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return FileType.TIFF
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return FileType.XLS
    if data.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            # damaged zip: trust the extension; the spreadsheet parser reports it as unreadable
            return FileType.XLSX if ext_type == FileType.XLSX else None
        return FileType.XLSX if any(n.startswith("xl/") for n in names) else None
    return None


def _looks_like_text(data: bytes) -> bool:
    head = data[:4096]
    if b"\x00" in head:
        return False
    for enc in ("utf-8", "cp1252"):
        try:
            head.decode(enc)
            return True
        except UnicodeDecodeError:
            continue
    return False


def detect_type(data: bytes, filename: str) -> FileType:
    if not data:
        raise CorruptFileError("empty file")
    ext = PurePath(filename).suffix.lower()
    ext_type = EXTENSIONS.get(ext)
    magic = _sniff(data, ext_type)

    if ext_type is None:
        if ext or magic is None:  # a named type we do not take (.docx, .txt...): refuse; no extension: trust content
            raise UnsupportedFileError(f"unsupported file type: {ext or 'no extension'}")
        return magic
    if ext_type == FileType.CSV:
        if magic is None and _looks_like_text(data):
            return FileType.CSV
        raise CorruptFileError("content does not match extension")
    if magic == ext_type:
        return magic
    if magic is not None and any(magic in f and ext_type in f for f in FAMILIES):
        return magic  # e.g. a JPEG saved as .png: still readable
    raise CorruptFileError("content does not match extension")
