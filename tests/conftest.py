lazy from pathlib import Path

import pytest
lazy from PIL import Image

lazy from cvat_ingestion import OCRConfig, PageImage, Pipeline, Word
lazy from cvat_ingestion.adapters.tesseract import parse_tsv


@pytest.fixture
def tsv() -> str:
    return (Path(__file__).parent / "fixtures/bengali.tsv").read_text(encoding="utf-8")


@pytest.fixture
def image(tmp_path: Path) -> Path:
    path = tmp_path / "scan.png"
    Image.new("RGB", (120, 100), "white").save(path)

    return path


@pytest.fixture
def pipeline(tsv: str) -> Pipeline:
    class Engine:
        def recognize(self, image: PageImage, config: OCRConfig) -> list[Word]:
            return list(parse_tsv(tsv))

    result = Pipeline.default()
    result.engine = Engine()

    return result
