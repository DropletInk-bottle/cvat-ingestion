from itertools import combinations
lazy import json
lazy from pathlib import Path
lazy from xml.etree import ElementTree as ET
lazy from zipfile import ZipFile

import pytest
lazy from PIL import Image
lazy from typer.testing import CliRunner

from cvat_ingestion import AnnotationLevel as Level
lazy from cvat_ingestion import OCRConfig, Pipeline
lazy from cvat_ingestion.adapters import tesseract
lazy from cvat_ingestion.frontends.cli import app


@pytest.mark.parametrize(
    "levels", [combo for n in (1, 2, 3) for combo in combinations(Level, n)]
)
def test_levels(
    pipeline: Pipeline, image: Path, tmp_path: Path, levels: tuple[Level, ...]
) -> None:
    with pipeline.process([image], OCRConfig(levels=levels)) as data:
        result = pipeline.export(data, tmp_path / "export.zip")

    expected = {Level.WORD: 4, Level.LINE: 3, Level.PARAGRAPH: 2}
    assert result.counts == {level: expected[level] for level in levels}

    labels = json.loads(result.labels.read_text())
    assert [l["name"] for l in labels] == list(levels)

    for label in labels:
        attrs = {attr["name"]: attr for attr in label["attributes"]}
        assert all(attr["values"] for attr in attrs.values())
        assert attrs["transcription"]["values"] == [""]
        assert attrs["transcription"]["default_value"] == ""

    with ZipFile(result.archive) as archive:
        root = ET.fromstring(archive.read("annotations.xml"))
        assert root.findtext("version") == "1.1"

        page = root.findall("image")[0]
        assert archive.read("images/" + page.attrib["name"]).startswith(b"\x89PNG")
        assert page.attrib["width"] == "120"
        assert len(page.findall("box")) == sum(result.counts.values())

        for label in labels:
            boxes = page.findall(f"box[@label='{label['name']}']")
            assert len(boxes) == result.counts[label["name"]]
            assert {a.attrib["name"] for a in boxes[0]} == {
                a["name"] for a in label["attributes"]
            }
            assert boxes[-1].findtext("attribute[@name='transcription']") == '"<&>'

        if Level.PARAGRAPH in levels:
            assert (
                page.findtext(
                    "box[@label='paragraph']/attribute[@name='transcription']"
                )
                == "আমি বাংলায়\nলিখি।"
            )


def test_cli(
    tmp_path: Path, image: Path, tsv: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fake(*args: str, env: dict[str, str] | None = None) -> str:
        if "--list-langs" not in args:
            assert env == {"OMP_THREAD_LIMIT": "1"}

        calls.append(args)
        return "ben\neng" if "--list-langs" in args else tsv

    monkeypatch.setattr(tesseract, "run", fake)
    out = tmp_path / "result.zip"
    args = [
        str(image),
        "--workers",
        "2",
        "--level",
        "all",
        "--boxes-only",
        "--lang",
        "ben+eng",
        "--output",
        str(out),
    ]

    result = CliRunner().invoke(app, args)

    assert result.exit_code == 0, result.output
    assert len(calls) == 2
    assert calls[-1][-5:] == ("-l", "ben+eng", "--psm", "3", "tsv")

    with ZipFile(out) as archive:
        root = ET.fromstring(archive.read("annotations.xml"))
        assert len(root.findall(".//box")) == 9
        assert all(
            a.text is None for a in root.findall(".//attribute[@name='transcription']")
        )

    result = CliRunner().invoke(app, [str(image), "--lang", "fra"])

    assert result.exit_code == 1 and "fra" in result.output


def test_blank_pages_orientation_and_duplicate_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tsv: str
) -> None:
    monkeypatch.setattr(
        tesseract,
        "run",
        lambda *args, **kwargs: (
            "ben" if "--list-langs" in args else tsv.splitlines()[0]
        ),
    )

    source = Image.new("RGB", (120, 100))
    exif = Image.Exif()
    exif[274] = 6

    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        source.save(tmp_path / name / "page.jpg", exif=exif)

    source.save(tmp_path / "scan.tiff", save_all=True, append_images=[source])

    pipeline = Pipeline.default()
    with pipeline.process([tmp_path]) as data:
        assert len(data.warnings) == 4
        assert len({p.image.path for p in data.pages}) == 4
        assert data.pages[0].image.width == 100

        result = pipeline.export(data, tmp_path / "blank.zip")

    with ZipFile(result.archive) as archive:
        root = ET.fromstring(archive.read("annotations.xml"))
        assert len(root.findall("image")) == 4
        assert not root.findall(".//box")


def test_library_cli_parity(
    image: Path,
    pipeline: Pipeline,
    tmp_path: Path,
    tsv: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        tesseract,
        "run",
        lambda *args, **kwargs: "ben" if "--list-langs" in args else tsv,
    )

    output = tmp_path / "result.zip"
    with pipeline.process([image]) as data:
        pipeline.export(data, output)

    with ZipFile(output) as archive:
        expected = archive.read("annotations.xml")

    output.unlink()

    result = CliRunner().invoke(app, [str(image), "--output", str(output)])

    assert result.exit_code == 0, result.output

    with ZipFile(output) as archive:
        assert archive.read("annotations.xml") == expected


def test_keep_export_when_upload_fails(
    image: Path, tmp_path: Path, tsv: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CVAT_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        tesseract,
        "run",
        lambda *args, **kwargs: "ben" if "--list-langs" in args else tsv,
    )

    output = tmp_path / "keep.zip"

    result = CliRunner().invoke(app, [str(image), "--output", str(output), "--upload"])

    assert result.exit_code == 1 and "access token" in result.output
    assert output.exists() and output.with_suffix(".labels.json").exists()
