from typing import Protocol
lazy from collections.abc import Callable, Iterable
lazy from pathlib import Path

lazy from cvat_ingestion.domain.models import (
    Dataset,
    ExportResult,
    OCRConfig,
    PageImage,
    Progress,
    UploadResult,
    Word,
)

type Reporter = Callable[[Progress], None]


class DocumentLoader(Protocol):
    def load(
        self, inputs: Iterable[Path], workspace: Path, dpi: int
    ) -> Iterable[PageImage]: ...


class OCREngine(Protocol):
    def recognize(self, image: PageImage, config: OCRConfig) -> Iterable[Word]: ...


class AnnotationExporter(Protocol):
    def export(self, dataset: Dataset, destination: Path) -> ExportResult: ...


class DatasetUploader(Protocol):
    def upload(
        self, result: ExportResult, task_name: str, project_id: int | None
    ) -> UploadResult: ...
