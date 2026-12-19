from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
lazy from collections.abc import Generator, Iterable
lazy from pathlib import Path
lazy from tempfile import TemporaryDirectory
lazy from typing import Self

from cvat_ingestion.application.interfaces import (
    AnnotationExporter,
    DatasetUploader,
    DocumentLoader,
    OCREngine,
    Reporter,
)
from cvat_ingestion.domain.models import OCRConfig
lazy from cvat_ingestion.adapters.cvat import CVATExporter
lazy from cvat_ingestion.adapters.documents import FileLoader
lazy from cvat_ingestion.adapters.tesseract import Tesseract
lazy from cvat_ingestion.application.hierarchy import hierarchy
lazy from cvat_ingestion.domain.models import (
    Dataset,
    ExportResult,
    IngestionError,
    Page,
    Progress,
    UploadResult,
)

DEFAULT_CONFIG = OCRConfig()


@dataclass
class Pipeline:
    loader: DocumentLoader
    engine: OCREngine
    exporters: Mapping[str, AnnotationExporter]
    uploader: DatasetUploader | None = None
    report: Reporter = lambda event: None

    @classmethod
    def default(
        cls, *, uploader: DatasetUploader | None = None, report: Reporter | None = None
    ) -> Self:
        return cls(
            FileLoader(),
            Tesseract(),
            {"cvat": CVATExporter()},
            uploader,
            report or (lambda event: None),
        )

    @contextmanager
    def process(
        self, inputs: Iterable[str | Path], config: OCRConfig = DEFAULT_CONFIG
    ) -> Generator[Dataset]:
        with TemporaryDirectory(prefix="cvat-ingestion-") as workspace:
            pages = []
            warnings = []

            self.report(Progress("loading"))
            images = self.loader.load(map(Path, inputs), Path(workspace), config.dpi)

            for i, image in enumerate(images, 1):
                self.report(Progress("ocr", i, image.source))
                regions = hierarchy(image, self.engine.recognize(image, config))

                if not regions:
                    warnings.append(
                        f"No text detected on {image.source} page {image.source_page}"
                    )

                pages.append(Page(image, regions))

            if not pages:
                raise IngestionError("No supported pages found.")

            yield Dataset(tuple(pages), config, tuple(warnings))

    def export(
        self,
        dataset: Dataset,
        destination: str | Path = "dataset.zip",
        format: str = "cvat",
    ) -> ExportResult:
        if format not in self.exporters:
            raise IngestionError(f"Unknown annotation format: {format}")

        self.report(Progress("export"))
        return self.exporters[format].export(dataset, Path(destination))

    def upload(
        self, result: ExportResult, task_name: str, project_id: int | None = None
    ) -> UploadResult:
        if self.uploader is None:
            raise IngestionError("Configure an uploader before calling upload().")

        self.report(Progress("upload"))
        return self.uploader.upload(result, task_name, project_id)
