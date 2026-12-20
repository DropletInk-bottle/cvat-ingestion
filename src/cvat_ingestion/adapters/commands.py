lazy import os
lazy import subprocess

lazy from cvat_ingestion.domain.models import IngestionError


def run(*args: str, env: dict[str, str] | None = None) -> str:
    try:
        process = subprocess.run(
            args,
            capture_output=True,
            check=False,
            encoding="utf-8",
            env={**os.environ, "LC_ALL": "C", **(env or {})},
        )
    except FileNotFoundError as exc:
        package = "tesseract-ocr" if args[0] == "tesseract" else "poppler-utils"
        raise IngestionError(f"Missing {args[0]}. Install {package}.") from exc

    if process.returncode:
        raise IngestionError(f"{args[0]} failed: {process.stderr.strip()}")

    return process.stdout
