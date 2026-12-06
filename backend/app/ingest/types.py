from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Literal


class FileType(str, enum.Enum):
    PDF = "pdf"
    JPG = "jpg"
    PNG = "png"
    TIFF = "tiff"
    XLSX = "xlsx"
    XLS = "xls"
    CSV = "csv"

    @property
    def is_image(self) -> bool:
        return self in (FileType.JPG, FileType.PNG, FileType.TIFF)

    @property
    def is_sheet(self) -> bool:
        return self in (FileType.XLSX, FileType.XLS, FileType.CSV)


CONTENT_TYPES = {
    FileType.PDF: "application/pdf", FileType.JPG: "image/jpeg", FileType.PNG: "image/png",
    FileType.TIFF: "image/tiff", FileType.CSV: "text/csv",
    FileType.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    FileType.XLS: "application/vnd.ms-excel",
}


class UnsupportedFileError(Exception):
    """File type we do not accept (-> HTTP 415)."""


class CorruptFileError(Exception):
    """File cannot be read. The message is shown to users; it is not retried."""


class EncryptedFileError(CorruptFileError):
    pass


@dataclass
class PageText:
    page_no: int
    text: str
    method: Literal["text", "ocr", "sheet"]
    ocr_confidence: float | None = None


@dataclass
class TableData:
    sheet: str
    header: list[str]
    rows: list[list[str]]
