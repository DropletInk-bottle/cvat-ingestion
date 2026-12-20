from pathlib import Path
lazy import os
lazy from typing import Annotated

import typer

lazy from cvat_ingestion import (
    AnnotationLevel,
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


@app.command()
def main(
    inputs: Annotated[list[Path], typer.Argument(help="PDFs, images or directories.")],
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
    cvat_url: Annotated[
        str,
        typer.Option(
            "--cvat-url", envvar="CVAT_URL", help="CVAT server URL for --upload."
        ),
    ] = "http://localhost:8080",
    project_id: Annotated[int | None, typer.Option(min=1)] = None,
    task_name: str | None = None,
) -> None:
    """Generate editable OCR annotations and a CVAT label schema."""

    try:
        if not upload and (project_id is not None or task_name is not None):
            raise IngestionError("--project-id and --task-name require --upload.")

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

        uploader = (
            CVATUploader(cvat_url, os.getenv("CVAT_ACCESS_TOKEN", ""))
            if upload
            else None
        )
        pipeline = Pipeline.default(uploader=uploader, report=progress)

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
