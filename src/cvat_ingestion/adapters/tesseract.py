lazy import csv
lazy from collections.abc import Iterator
lazy from io import StringIO
lazy from threading import Lock

lazy from cvat_ingestion.adapters.commands import run
lazy from cvat_ingestion.domain.models import (
    Box,
    IngestionError,
    OCRConfig,
    PageImage,
    Word,
)


def parse_tsv(tsv: str) -> Iterator[Word]:
    rows = csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {
        "level",
        "left",
        "top",
        "width",
        "height",
        "conf",
        "block_num",
        "par_num",
        "line_num",
        "text",
    }

    if not required.issubset(rows.fieldnames or ()):
        raise IngestionError("Invalid Tesseract TSV header.")

    for row in rows:
        try:
            if int(row["level"]) != 5 or not row["text"].strip():
                continue

            x, y = int(row["left"]), int(row["top"])
            yield Word(
                Box(x, y, x + int(row["width"]), y + int(row["height"])),
                row["text"].strip(),
                float(row["conf"]),
                int(row["block_num"]),
                int(row["par_num"]),
                int(row["line_num"]),
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise IngestionError(f"Invalid Tesseract TSV row {rows.line_num}") from exc


class Tesseract:
    def __init__(self) -> None:
        self._languages: set[str] | None = None
        self._lock = Lock()

    def recognize(self, image: PageImage, config: OCRConfig) -> Iterator[Word]:
        with self._lock:
            if self._languages is None:
                self._languages = set(run("tesseract", "--list-langs").splitlines())

        missing = set(config.languages) - self._languages
        if config.psm in (1, 12) and "osd" not in self._languages:
            missing.add("osd")

        if missing:
            raise IngestionError(
                f"Install missing Tesseract language data: {', '.join(sorted(missing))}"
            )

        tsv = run(
            "tesseract",
            str(image.path),
            "stdout",
            "-l",
            "+".join(config.languages),
            "--psm",
            str(config.psm),
            "tsv",
            # Avoid multiplying OpenMP threads by the number of active pages.
            env={"OMP_THREAD_LIMIT": "1"} if config.workers > 1 else None,
        )

        yield from parse_tsv(tsv)
