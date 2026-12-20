from pathlib import Path
lazy import os
lazy from typing import Annotated

import typer

lazy from cvat_ingestion import (
    AnnotationLevel,
    ExportResult,
    IngestionError,
    OCRConfig,
    Pipeline,
    Progress,
)
lazy from cvat_ingestion.adapters.upload import CVATUploader

app = typer.Typer(pretty_exceptions_show_locals=False)


def parse_levels(value: str) -> tuple[AnnotationLevel, ...]:
    if value == "all":
        return tuple(AnnotationLevel)

    try:
        return tuple(AnnotationLevel(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise IngestionError("Use --level word,line,paragraph or all.") from exc


def progress(event: Progress) -> None:
    if event.page is not None:
        typer.echo(f"OCR page {event.page} ({event.source})", err=True)
    else:
        typer.echo(event.stage.capitalize(), err=True)


def saved_export(inputs: list[Path]) -> ExportResult:
    if len(inputs) != 1 or inputs[0].suffix.lower() != ".zip":
        raise IngestionError("--upload-only requires exactly one exported ZIP file.")

    archive = inputs[0]
    labels = archive.with_suffix(".labels.json")
    for path in (archive, labels):
        if not path.is_file():
            raise IngestionError(f"Missing export file: {path}")

    return ExportResult(archive, labels, counts={})


@app.command()
def main(
    inputs: Annotated[
        list[Path],
        typer.Argument(help="PDFs, images, directories or one ZIP with --upload-only."),
    ],
    lang: Annotated[
        str, typer.Option(help="Tesseract languages, e.g. ben+eng.")
    ] = "ben",
    level: Annotated[
        str,
        typer.Option(
            help="word, line, paragraph, a comma-separated combination, or all."
        ),
    ] = "word",
    dpi: Annotated[int, typer.Option(help="PDF render resolution.")] = 300,
    psm: Annotated[int, typer.Option(help="Tesseract page segmentation mode.")] = 3,
    workers: Annotated[
        int | None,
        typer.Option(
            min=1, help="Concurrent OCR pages (default: available CPUs, up to 4)."
        ),
    ] = None,
    boxes_only: Annotated[
        bool, typer.Option("--boxes-only", help="Leave transcriptions empty.")
    ] = False,
    format: str = "cvat",
    output: Path = Path("dataset.zip"),
    upload: Annotated[
        bool, typer.Option("--upload", help="Create a new CVAT task.")
    ] = False,
    upload_only: Annotated[
        bool,
        typer.Option(
            "--upload-only",
            help="Upload an existing ZIP and matching .labels.json without running OCR.",
        ),
    ] = False,
    cvat_url: Annotated[
        str,
        typer.Option(
            "--cvat-url", envvar="CVAT_URL", help="CVAT server URL for uploads."
        ),
    ] = "http://localhost:8080",
    project_id: Annotated[int | None, typer.Option(min=1)] = None,
    task_name: str | None = None,
) -> None:
    """Generate editable OCR annotations and a CVAT label schema."""

    try:
        if upload and upload_only:
            raise IngestionError("Use either --upload or --upload-only.")

        if not (upload or upload_only) and (
            project_id is not None or task_name is not None
        ):
            raise IngestionError(
                "--project-id and --task-name require --upload or --upload-only."
            )

        uploader = (
            CVATUploader(cvat_url, os.getenv("CVAT_ACCESS_TOKEN", ""))
            if upload or upload_only
            else None
        )
        pipeline = Pipeline.default(uploader=uploader, report=progress)

        if upload_only:
            result = saved_export(inputs)
            name = task_name or result.archive.stem
            typer.echo(pipeline.upload(result, name, project_id).url)
            return

        config = OCRConfig(
            tuple(lang.split("+")),
            parse_levels(level),
            dpi,
            psm,
            boxes_only,
            workers=workers
            if workers is not None
            else min(4, os.process_cpu_count() or 1),
        )

        if format not in pipeline.exporters:
            raise IngestionError(f"Unknown annotation format: {format}")

        with pipeline.process(inputs, config) as dataset:
            for warning in dataset.warnings:
                typer.echo(f"Warning: {warning}", err=True)

            result = pipeline.export(dataset, output, format)
            counts = ", ".join(f"{key.value}={n}" for key, n in result.counts.items())
            typer.echo(
                f"{len(dataset.pages)} pages, {counts}, {len(dataset.warnings)} warnings"
            )
            typer.echo(f"Saved {result.archive} and {result.labels}")

        if upload:
            name = task_name or inputs[0].resolve().stem
            typer.echo(pipeline.upload(result, name, project_id).url)
    except (IngestionError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
