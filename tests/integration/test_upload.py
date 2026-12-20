lazy import json
lazy import sys
lazy from pathlib import Path
lazy from types import SimpleNamespace
lazy from unittest.mock import MagicMock
lazy from xml.etree import ElementTree as ET

import pytest
lazy from typer.testing import CliRunner

lazy from cvat_ingestion import ExportResult, Pipeline, UploadError
lazy from cvat_ingestion.adapters import tesseract
lazy from cvat_ingestion.adapters.upload import CVATUploader
lazy from cvat_ingestion.frontends import cli


@pytest.mark.parametrize(
    ("env_url", "args", "expected"),
    [
        (None, [], "http://localhost:8080"),
        ("https://remote.test", [], "https://remote.test"),
        (
            "https://remote.test",
            ["--cvat-url", "http://localhost:9000"],
            "http://localhost:9000",
        ),
    ],
)
def test_cli_upload_url_precedence(
    image: Path,
    tmp_path: Path,
    tsv: str,
    monkeypatch: pytest.MonkeyPatch,
    env_url: str | None,
    args: list[str],
    expected: str,
) -> None:
    monkeypatch.setenv("CVAT_HOST", "compose.test")
    monkeypatch.setenv("CVAT_ACCESS_TOKEN", "test-token")
    if env_url is None:
        monkeypatch.delenv("CVAT_URL", raising=False)
    else:
        monkeypatch.setenv("CVAT_URL", env_url)

    monkeypatch.setattr(
        tesseract,
        "run",
        lambda *args, **kwargs: "ben" if "--list-langs" in args else tsv,
    )
    uploader = MagicMock()
    monkeypatch.setattr(cli, "CVATUploader", uploader)

    result = CliRunner().invoke(
        cli.app, [str(image), "--output", str(tmp_path / "data.zip"), "--upload", *args]
    )

    assert result.exit_code == 0, result.output
    uploader.assert_called_once_with(expected, "test-token")
    uploader.return_value.upload.assert_called_once()


@pytest.fixture
def exported(pipeline: Pipeline, image: Path, tmp_path: Path) -> ExportResult:
    with pipeline.process([image]) as data:
        return pipeline.export(data, tmp_path / "data.zip")


@pytest.mark.parametrize("project_id", [None, 9])
def test_upload(exported: ExportResult, project_id: int | None) -> None:
    factory = MagicMock()
    client = factory.return_value.__enter__.return_value

    labels = json.loads(exported.labels.read_text())
    client.projects.retrieve.return_value.get_labels.return_value = json.loads(
        exported.labels.read_text(), object_hook=lambda o: SimpleNamespace(**o)
    )

    task = client.tasks.create.return_value
    task.id = 42

    def check_images(images: list[str], params: dict) -> None:
        assert len(images) == 1 and Path(images[0]).is_file()

    def check_xml(name: str, path: Path) -> None:
        assert name == "CVAT 1.1"
        assert ET.parse(path).find("image") is not None

    task.upload_data.side_effect = check_images
    task.import_annotations.side_effect = check_xml

    uploader = CVATUploader("https://example.test/", "secret", factory)
    result = Pipeline.default(uploader=uploader).upload(exported, "review", project_id)

    assert result.task_id == 42 and result.url == "https://example.test/tasks/42"
    assert "secret" not in repr(uploader)
    factory.assert_called_once_with(host="https://example.test", access_token="secret")

    expected = {"project_id": 9} if project_id else {"labels": labels}
    client.tasks.create.assert_called_once_with({"name": "review", **expected})
    task.upload_data.assert_called_once()
    task.import_annotations.assert_called_once()


def test_upload_failures(exported: ExportResult) -> None:
    factory = MagicMock()
    client = factory.return_value.__enter__.return_value

    uploader = CVATUploader("https://example.test", "secret", factory)

    with pytest.raises(UploadError, match="rectangle"):
        uploader.upload(exported, "test", 9)
    client.tasks.create.assert_not_called()

    task = client.tasks.create.return_value
    task.id = 123
    task.import_annotations.side_effect = RuntimeError("secret")

    with pytest.raises(UploadError, match="/tasks/123") as error:
        uploader.upload(exported, "test")

    assert error.value.task_id == 123 and "secret" not in str(error.value)
    assert exported.archive.exists()


def test_missing_sdk_reports_install_command(
    exported: ExportResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "cvat_sdk", None)
    uploader = CVATUploader("https://example.test", "secret")

    with pytest.raises(UploadError, match="uv run --with cvat-sdk"):
        uploader.upload(exported, "review")


@pytest.mark.parametrize("project_id", [None, 9])
def test_cli_upload_only(
    exported: ExportResult, monkeypatch: pytest.MonkeyPatch, project_id: int | None
) -> None:
    archive = exported.archive
    original = (archive.read_bytes(), exported.labels.read_bytes())
    factory = MagicMock()
    client = factory.return_value.__enter__.return_value
    client.projects.retrieve.return_value.get_labels.return_value = json.loads(
        exported.labels.read_text(), object_hook=lambda obj: SimpleNamespace(**obj)
    )
    task = client.tasks.create.return_value
    task.id = 17
    monkeypatch.setenv("CVAT_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(
        cli, "CVATUploader", lambda host, token: CVATUploader(host, token, factory)
    )
    monkeypatch.setattr(
        Pipeline, "process", MagicMock(side_effect=AssertionError("Unexpected OCR"))
    )
    monkeypatch.setattr(
        Pipeline, "export", MagicMock(side_effect=AssertionError("Unexpected export"))
    )

    args = ["--upload-only", str(archive), "--cvat-url", "https://example.test"]
    if project_id:
        args.extend(["--project-id", str(project_id), "--task-name", "Review"])

    result = CliRunner().invoke(cli.app, args)

    assert result.exit_code == 0, result.output
    assert "https://example.test/tasks/17" in result.output
    spec = client.tasks.create.call_args.args[0]
    if project_id:
        assert spec == {"name": "Review", "project_id": project_id}
    else:
        assert spec == {"name": "data", "labels": json.loads(original[1])}

    task.upload_data.assert_called_once()
    task.import_annotations.assert_called_once()
    assert (archive.read_bytes(), exported.labels.read_bytes()) == original


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["missing.zip"], "missing.zip"),
        (["data.zip"], "data.labels.json"),
        (["a.zip", "b.zip"], "exactly one"),
        (["scan.jpg"], "exactly one"),
        (["--upload", "data.zip"], "either"),
    ],
)
def test_invalid_upload_only_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], error: str
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.zip").touch()
    upload = MagicMock()
    monkeypatch.setattr(Pipeline, "upload", upload)

    result = CliRunner().invoke(cli.app, ["--upload-only", *args])

    assert result.exit_code == 1
    assert error in result.output
    upload.assert_not_called()


def test_upload_rejects_corrupt_export(exported: ExportResult) -> None:
    factory = MagicMock()
    uploader = CVATUploader("https://example.test", "test-token", factory)
    exported.archive.write_bytes(b"broken")
    with pytest.raises(UploadError, match="Invalid ZIP"):
        uploader.upload(exported, "retry")

    exported.labels.write_text("[]")
    with pytest.raises(UploadError, match="Invalid CVAT label schema"):
        uploader.upload(exported, "retry")

    factory.assert_not_called()
