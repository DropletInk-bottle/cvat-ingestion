from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
lazy import re


class IngestionError(Exception):
    """An actionable input, processing or delivery failure."""


class UploadError(IngestionError):
    def __init__(self, message: str, task_id: int | None = None):
        self.task_id = task_id
        super().__init__(message)


class AnnotationLevel(StrEnum):
    WORD = "word"
    LINE = "line"
    PARAGRAPH = "paragraph"


@dataclass(frozen=True)
class OCRConfig:
    languages: tuple[str, ...] = ("ben",)
    levels: tuple[AnnotationLevel, ...] = (AnnotationLevel.WORD,)
    dpi: int = 300
    psm: int = 3
    boxes_only: bool = False
    workers: int = 1

    def __post_init__(self) -> None:
        if self.workers < 1:
            raise IngestionError("Use at least one OCR worker.")

        if not self.languages or any(
            not re.fullmatch(r"\w+(?:[./-]\w+)*", lang) for lang in self.languages
        ):
            raise IngestionError("Use language codes such as ben or ben+eng.")

        if not self.levels or any(
            not isinstance(level, AnnotationLevel) for level in self.levels
        ):
            raise IngestionError("Select word, line or paragraph annotations.")

        if len(set(self.levels)) != len(self.levels):
            raise IngestionError("Select each annotation level only once.")

        if self.dpi <= 0 or self.psm not in {1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13}:
            raise IngestionError("Use positive DPI and an OCR-capable PSM (1 or 3–13).")


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self) -> None:
        if not (0 <= self.left < self.right and 0 <= self.top < self.bottom):
            raise IngestionError(f"Invalid bounding box: {self}")


@dataclass(frozen=True)
class Word:
    box: Box
    text: str
    confidence: float
    block: int
    paragraph: int
    line: int


@dataclass(frozen=True)
class Region:
    level: AnnotationLevel
    box: Box
    text: str
    confidence: float
    reading_order: int
    paragraph_id: int
    line_id: int | None = None


@dataclass(frozen=True)
class PageImage:
    path: Path
    width: int
    height: int
    source: Path
    source_page: int


@dataclass(frozen=True)
class Page:
    image: PageImage
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class Dataset:
    pages: tuple[Page, ...]
    config: OCRConfig
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Progress:
    stage: str
    page: int | None = None
    source: Path | None = None


@dataclass(frozen=True)
class ExportResult:
    archive: Path
    labels: Path
    counts: dict[AnnotationLevel, int]


@dataclass(frozen=True)
class UploadResult:
    task_id: int
    url: str
