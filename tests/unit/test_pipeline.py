lazy from dataclasses import replace
lazy from pathlib import Path
lazy from threading import Event
lazy from unittest.mock import Mock

import pytest

lazy from cvat_ingestion import AnnotationLevel as Level
lazy from cvat_ingestion import (
    Box,
    IngestionError,
    OCRConfig,
    PageImage,
    Pipeline,
    Progress,
    Word,
)
lazy from cvat_ingestion.adapters.tesseract import parse_tsv


def test_default_reporters_accept_progress(pipeline: Pipeline) -> None:
    direct = Pipeline(pipeline.loader, pipeline.engine, pipeline.exporters)
    event = Progress("loading")

    direct.report(event)
    pipeline.report(event)


def test_default_pipeline_preserves_falsy_reporter() -> None:
    class Reporter:
        def __bool__(self) -> bool:
            return False

        def __call__(self, event: Progress) -> None:
            events.append(event)

    events: list[Progress] = []
    pipeline = Pipeline.default(report=Reporter())
    pipeline.report(Progress("loading"))

    assert events == [Progress("loading")]


def test_hierarchy_and_reuse(pipeline: Pipeline, tmp_path: Path, image: Path) -> None:
    engine = Mock(wraps=pipeline.engine)
    pipeline.engine = engine
    events = []
    pipeline.report = events.append

    with pipeline.process([image]) as data:
        page = data.pages[0]
        assert page.image.path.exists()

        words, lines, paragraphs = [
            [r for r in page.regions if r.level == level] for level in Level
        ]

        assert [w.line_id for w in words] == [1, 1, 2, 3]
        assert [w.paragraph_id for w in words] == [1, 1, 1, 2]
        assert [w.reading_order for w in words] == [1, 2, 3, 4]

        assert lines[0].confidence == 70
        assert lines[0].box == Box(1, 3, 68, 15)

        assert paragraphs[0].confidence == 50
        assert paragraphs[0].box == Box(1, 3, 68, 30)
        assert paragraphs[0].text == "আমি বাংলায়\nলিখি।"

        assert pipeline.export(data, tmp_path / "a.zip").counts == {Level.WORD: 4}
        other = replace(data, config=OCRConfig(levels=(Level.LINE,)))
        assert pipeline.export(other, tmp_path / "b.zip").counts == {Level.LINE: 3}

    assert not page.image.path.exists()
    engine.recognize.assert_called_once()
    assert [e.stage for e in events] == ["loading", "ocr", "export", "export"]


@pytest.mark.parametrize(
    "config",
    [
        {"languages": ()},
        {"levels": ()},
        {"psm": 2},
        {"dpi": 0},
        {"workers": 0},
        {"workers": -1},
        {"languages": ("ben+eng",)},
    ],
)
def test_invalid_configuration(config: dict) -> None:
    with pytest.raises(IngestionError):
        OCRConfig(**config)


def test_bad_inputs(pipeline: Pipeline, tmp_path: Path) -> None:
    for source in [tmp_path, tmp_path / "missing.jpg", tmp_path / "invalid.png"]:
        if source.suffix == ".png":
            source.write_bytes(b"invalid")

        with pytest.raises(IngestionError), pipeline.process([source]):
            pytest.fail("Expected input failure")

    with pytest.raises(IngestionError):
        list(parse_tsv("invalid"))


def test_workspace_cleanup_on_failure(pipeline: Pipeline, image: Path) -> None:
    with pytest.raises(IngestionError), pipeline.process([image]) as data:
        path = data.pages[0].image.path
        pipeline.export(data, format="unknown")

    assert not path.exists()


def test_parallel_pages_keep_input_order(pipeline: Pipeline, image: Path) -> None:
    second_done = Event()
    finished = []
    events = []

    class Engine:
        def recognize(self, image: PageImage, config: OCRConfig) -> list[Word]:
            name = image.path.name
            if name == "page_00000001.png":
                assert second_done.wait(timeout=5)

            finished.append(name)
            second_done.set()
            return [Word(Box(0, 0, 1, 1), name, 90, 1, 1, 1)]

    pipeline.engine = Engine()
    pipeline.report = events.append

    with pipeline.process([image, image], OCRConfig(workers=2)) as data:
        expected = ["page_00000001.png", "page_00000002.png"]
        assert finished == expected[::-1]
        assert [p.image.path.name for p in data.pages] == expected
        assert [p.regions[0].text for p in data.pages] == expected
        assert [e.page for e in events if e.stage == "ocr"] == [1, 2]


def test_parallel_failure_cleans_workspace(pipeline: Pipeline, image: Path) -> None:
    paths = []

    class Engine:
        def recognize(self, image: PageImage, config: OCRConfig) -> list[Word]:
            paths.append(image.path)
            raise IngestionError("OCR failed")

    pipeline.engine = Engine()

    with (
        pytest.raises(IngestionError, match="OCR failed"),
        pipeline.process([image, image], OCRConfig(workers=2)),
    ):
        pytest.fail("Expected worker failure")

    assert paths and all(not path.parent.exists() for path in paths)
