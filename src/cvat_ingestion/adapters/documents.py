lazy import re
lazy from collections.abc import Iterable, Iterator
lazy from pathlib import Path

lazy from PIL import Image, ImageOps, ImageSequence

lazy from cvat_ingestion.adapters.commands import run
lazy from cvat_ingestion.domain.models import IngestionError, PageImage

SUPPORTED = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pdf"}


def sources(inputs: Iterable[Path]) -> Iterator[Path]:
    for item in inputs:
        if item.is_dir():
            yield from sorted(
                p
                for p in item.rglob("*")
                if p.is_file() and p.suffix.lower() in SUPPORTED
            )
        elif item.is_file() and item.suffix.lower() in SUPPORTED:
            yield item
        else:
            raise IngestionError(f"Missing or unsupported input: {item}")


def render_pdf(source: Path, workspace: Path, dpi: int) -> Iterator[Image.Image]:
    filename = str(source.resolve())
    match = re.search(r"^Pages:\s+(\d+)", run("pdfinfo", filename), re.MULTILINE)
    if not match or not int(match[1]):
        raise IngestionError(f"No PDF pages in {source}")

    prefix = workspace / "render"
    for i in range(1, int(match[1]) + 1):
        run(
            "pdftoppm",
            "-png",
            "-singlefile",
            "-r",
            str(dpi),
            "-f",
            str(i),
            "-l",
            str(i),
            filename,
            str(prefix),
        )

        with Image.open(prefix.with_suffix(".png")) as page:
            yield page


def frames(source: Path, workspace: Path, dpi: int) -> Iterator[Image.Image]:
    if source.suffix.lower() == ".pdf":
        yield from render_pdf(source, workspace, dpi)
    else:
        with Image.open(source) as image:
            yield from ImageSequence.Iterator(image)


class FileLoader:
    def load(
        self, inputs: Iterable[Path], workspace: Path, dpi: int
    ) -> Iterator[PageImage]:
        index = 0

        for source in sources(inputs):
            try:
                for n, frame in enumerate(frames(source, workspace, dpi), 1):
                    index += 1
                    path = workspace / f"page_{index:08d}.png"

                    image = ImageOps.exif_transpose(frame)
                    if "A" in image.getbands() or "transparency" in image.info:
                        rgba = image.convert("RGBA")
                        image = Image.new("RGB", rgba.size, "white")
                        image.paste(rgba, mask=rgba.getchannel("A"))

                    image.convert("RGB").save(path)
                    yield PageImage(path, image.width, image.height, source, n)
            except (
                OSError,
                ValueError,
                Image.DecompressionBombError,
                IngestionError,
            ) as exc:
                raise IngestionError(f"Cannot load {source}: {exc}") from exc
