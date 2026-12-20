from shutil import which
lazy from pathlib import Path

import pytest
lazy from PIL import Image, ImageDraw, ImageFont

lazy from cvat_ingestion import AnnotationLevel, OCRConfig, Pipeline
lazy from cvat_ingestion.adapters import documents


def test_render_pdf(
    tmp_path: Path, pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    source = tmp_path / "book.pdf"
    source.touch()

    def run(*args: str) -> str:
        if args[0] == "pdfinfo":
            return "Pages:   2\n"

        calls.append(args)
        Image.new("RGB", (120, 100)).save(args[-1] + ".png")
        return ""

    monkeypatch.setattr(documents, "run", run)

    with pipeline.process([source], OCRConfig(dpi=150)) as data:
        assert [page.image.source_page for page in data.pages] == [1, 2]

    for i, args in enumerate(calls, 1):
        assert args[:-2] == (
            "pdftoppm",
            "-png",
            "-singlefile",
            "-r",
            "150",
            "-f",
            str(i),
            "-l",
            str(i),
        )


@pytest.mark.skipif(
    not all(which(cmd) for cmd in ("pdfinfo", "pdftoppm", "tesseract")),
    reason="Install Poppler and Tesseract for live OCR",
)
def test_live_pdf(tmp_path: Path) -> None:
    page = Image.new("RGB", (700, 180), "white")
    ImageDraw.Draw(page).text(
        (30, 35), "HELLO WORLD", font=ImageFont.load_default(size=70), fill="black"
    )

    source = tmp_path / "pages.pdf"
    page.save(source, resolution=150, save_all=True, append_images=[page])

    with Pipeline.default().process(
        [source], OCRConfig(languages=("eng", "ben"), dpi=150, psm=6, workers=2)
    ) as data:
        assert len(data.pages) == 2

        for item in data.pages:
            assert any(
                r.level == AnnotationLevel.WORD and "HELLO" in r.text.upper()
                for r in item.regions
            )
