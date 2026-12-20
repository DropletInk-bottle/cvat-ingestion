from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
lazy from collections.abc import Generator, Iterable
lazy from concurrent.futures import ThreadPoolExecutor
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
    PageImage,
    Progress,
    UploadResult,
)

DEFAULT_CONFIG = OCRConfig()


def _ignore_progress(event: Progress) -> None:
    """Discard progress events when no reporter was supplied."""


@dataclass
class Pipeline:
    loader: DocumentLoader
    engine: OCREngine
    exporters: Mapping[str, AnnotationExporter]
    uploader: DatasetUploader | None = None
    report: Reporter = field(default_factory=lambda: _ignore_progress)

    @classmethod
    def default(
        cls, *, uploader: DatasetUploader | None = None, report: Reporter | None = None
    ) -> Self:
        return cls(
            FileLoader(),
            Tesseract(),
            {"cvat": CVATExporter()},
            uploader,
            report if report is not None else _ignore_progress,
        )

    def _pages(self, images: Iterable[PageImage], config: OCRConfig) -> Iterable[Page]:
        def pending() -> Iterable[PageImage]:
            for i, image in enumerate(images, 1):
                self.report(Progress("ocr", i, image.source))
                yield image

        def recognize(image: PageImage) -> Page:
            return Page(image, hierarchy(image, self.engine.recognize(image, config)))

        if config.workers == 1:
            yield from map(recognize, pending())
            return

        # Keep loading and reporting on the caller thread. Ordered map bounds
        # read-ahead and joins workers before the workspace can be removed.
        with ThreadPoolExecutor(max_workers=config.workers) as pool:
            yield from pool.map(recognize, pending(), buffersize=config.workers)

    @contextmanager
    def process(
        self, inputs: Iterable[str | Path], config: OCRConfig = DEFAULT_CONFIG
    ) -> Generator[Dataset]:
        with TemporaryDirectory(prefix="cvat-ingestion-") as workspace:
            pages = []
            warnings = []

            self.report(Progress("loading"))
            images = self.loader.load(map(Path, inputs), Path(workspace), config.dpi)

            for page in self._pages(images, config):
                if not page.regions:
                    image = page.image
                    warnings.append(
                        f"No text detected on {image.source} page {image.source_page}"
                    )

                pages.append(page)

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
