lazy import json
lazy import sys
lazy from pathlib import Path
lazy from types import SimpleNamespace
lazy from unittest.mock import MagicMock
lazy from xml.etree import ElementTree as ET

import pytest

lazy from cvat_ingestion import ExportResult, Pipeline, UploadError
lazy from cvat_ingestion.adapters.upload import CVATUploader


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
