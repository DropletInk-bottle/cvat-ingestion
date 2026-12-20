from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypedDict
lazy import json
lazy from pathlib import Path
lazy from tempfile import TemporaryDirectory
lazy from zipfile import BadZipFile, ZipFile

lazy from cvat_sdk import make_client  # ty: ignore[import-not-found]

from cvat_ingestion.adapters.cvat import LabelSpec
lazy from cvat_ingestion.domain.models import ExportResult, UploadError, UploadResult


class StandaloneTaskSpec(TypedDict):
    name: str
    labels: list[LabelSpec]


class ProjectTaskSpec(TypedDict):
    name: str
    project_id: int


def validate_labels(existing: list[Any], required: list[LabelSpec]) -> None:
    by_name = {label.name: label for label in existing}

    for spec in required:
        label = by_name.get(spec["name"])
        if label is None or getattr(label.type, "value", label.type) not in (
            "rectangle",
            "any",
        ):
            raise UploadError(f"Project needs a rectangle label named {spec['name']}.")

        attrs = {a.name: a for a in label.attributes}
        for expected in spec["attributes"]:
            attr = attrs.get(expected["name"])
            if (
                attr is None
                or getattr(attr.input_type, "value", attr.input_type)
                != expected["input_type"]
            ):
                raise UploadError(
                    f"Project needs {label.name}.{expected['name']} as {expected['input_type']}."
                )


@dataclass
class CVATUploader:
    host: str
    token: str = field(repr=False)
    client_factory: Callable[..., Any] | None = None

    def upload(
        self, result: ExportResult, task_name: str, project_id: int | None = None
    ) -> UploadResult:
        if not self.host or not self.token:
            raise UploadError("Provide a CVAT host and access token.")

        try:
            factory = self.client_factory or make_client
        except ImportError as exc:
            raise UploadError(
                "Upload requires the CVAT SDK. Run uv run --with cvat-sdk cvat-ingest …"
            ) from exc

        task_id = None
        host = self.host.rstrip("/")

        try:
            labels: list[LabelSpec] = json.loads(
                result.labels.read_text(encoding="utf-8")
            )
            if (
                not isinstance(labels, list)
                or not labels
                or not all(
                    isinstance(label, dict)
                    and label.get("name")
                    and isinstance(label.get("attributes"), list)
                    for label in labels
                )
            ):
                raise UploadError(f"Invalid CVAT label schema: {result.labels}")

            with (
                ZipFile(result.archive) as archive,
                TemporaryDirectory() as directory,
                factory(host=host, access_token=self.token) as client,
            ):
                spec: StandaloneTaskSpec | ProjectTaskSpec
                if project_id is None:
                    spec = {"name": task_name, "labels": labels}
                else:
                    validate_labels(
                        client.projects.retrieve(project_id).get_labels(), labels
                    )
                    spec = {"name": task_name, "project_id": project_id}

                names = archive.namelist()
                if "annotations.xml" not in names:
                    raise UploadError(f"Missing annotations.xml in {result.archive}")

                images = sorted(
                    archive.extract(name, directory)
                    for name in names
                    if name.startswith("images/") and name.endswith(".png")
                )
                if not images:
                    raise UploadError("No images found in the dataset.")

                xml = Path(archive.extract("annotations.xml", directory))

                task = client.tasks.create(spec)
                task_id = int(task.id)
                task.upload_data(images, params={"image_quality": 100})
                task.import_annotations("CVAT 1.1", xml)

                return UploadResult(task_id, f"{host}/tasks/{task_id}")
        except BadZipFile as exc:
            raise UploadError(f"Invalid ZIP archive: {result.archive}") from exc
        except UploadError:
            raise
        except Exception as exc:
            location = (
                f" Inspect {host}/tasks/{task_id}." if task_id is not None else ""
            )
            detail = str(exc).replace(self.token, "[redacted]")
            raise UploadError(
                f"CVAT upload failed: {detail}.{location}", task_id
            ) from exc
