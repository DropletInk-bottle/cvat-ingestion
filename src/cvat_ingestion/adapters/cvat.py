from typing import Literal, TypedDict
lazy import json
lazy import re
lazy from pathlib import Path
lazy from tempfile import TemporaryDirectory
lazy from xml.etree import ElementTree as ET
lazy from zipfile import ZIP_DEFLATED, ZipFile

from cvat_ingestion.domain.models import AnnotationLevel as Level
lazy from cvat_ingestion.domain.models import (
    Dataset,
    ExportResult,
    IngestionError,
    Region,
)

COLORS = {Level.WORD: "#23a455", Level.LINE: "#2575de", Level.PARAGRAPH: "#e48125"}
Z_ORDER = {Level.WORD: "2", Level.LINE: "1", Level.PARAGRAPH: "0"}


class AttributeSpec(TypedDict):
    name: str
    input_type: Literal["text", "number"]
    mutable: bool
    default_value: str
    values: list[str]


class LabelSpec(TypedDict):
    name: str
    type: Literal["rectangle"]
    color: str
    attributes: list[AttributeSpec]


def label_schema(levels: tuple[Level, ...]) -> list[LabelSpec]:
    labels: list[LabelSpec] = []

    for level in levels:
        attributes: list[AttributeSpec] = [
            {
                "name": "transcription",
                "input_type": "text",
                "mutable": False,
                "default_value": "",
                # CVAT's raw editor requires a value even for blank text.
                "values": [""],
            }
        ]

        names = ["confidence", "reading_order", "paragraph_id"]
        if level != Level.PARAGRAPH:
            names.append("line_id")

        for name in names:
            limits = (
                ["0", "100", "0.01"]
                if name == "confidence"
                else ["0", "2147483647", "1"]
            )
            attributes.append(
                {
                    "name": name,
                    "input_type": "number",
                    "mutable": False,
                    "default_value": "0",
                    "values": limits,
                }
            )

        labels.append(
            {
                "name": level.value,
                "type": "rectangle",
                "color": COLORS[level],
                "attributes": attributes,
            }
        )

    return labels


def metadata(root: ET.Element, labels: list[LabelSpec], size: int, name: str) -> None:
    ET.SubElement(root, "version").text = "1.1"
    task = ET.SubElement(ET.SubElement(root, "meta"), "task")

    for key, value in {
        "id": "0",
        "name": name,
        "size": str(size),
        "mode": "annotation",
        "start_frame": "0",
        "stop_frame": str(size - 1),
    }.items():
        ET.SubElement(task, key).text = value

    container = ET.SubElement(task, "labels")
    for label in labels:
        node = ET.SubElement(container, "label")
        for key in ("name", "color", "type"):
            ET.SubElement(node, key).text = label[key]

        attrs = ET.SubElement(node, "attributes")
        for attr in label["attributes"]:
            element = ET.SubElement(attrs, "attribute")
            for key in ("name", "mutable", "input_type", "default_value"):
                ET.SubElement(element, key).text = str(attr[key])

            ET.SubElement(element, "values").text = "\n".join(attr["values"])


def add_box(image: ET.Element, region: Region, boxes_only: bool) -> None:
    b = region.box
    box = ET.SubElement(
        image,
        "box",
        label=region.level.value,
        source="auto",
        occluded="0",
        xtl=str(b.left),
        ytl=str(b.top),
        xbr=str(b.right),
        ybr=str(b.bottom),
        z_order=Z_ORDER[region.level],
    )

    text = (
        ""
        if boxes_only
        else re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", region.text)
    )
    values = {
        "transcription": text,
        "confidence": f"{region.confidence:.2f}",
        "reading_order": str(region.reading_order),
        "paragraph_id": str(region.paragraph_id),
    }
    if region.line_id is not None:
        values["line_id"] = str(region.line_id)

    for key, value in values.items():
        ET.SubElement(box, "attribute", name=key).text = value


class CVATExporter:
    def export(self, dataset: Dataset, destination: Path) -> ExportResult:
        if destination.suffix.lower() != ".zip":
            raise IngestionError("CVAT output must end in .zip")

        labels_path = destination.with_suffix(".labels.json")
        labels = label_schema(dataset.config.levels)
        counts = dict.fromkeys(dataset.config.levels, 0)

        root = ET.Element("annotations")
        metadata(root, labels, len(dataset.pages), destination.stem)

        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as work:
            archive = Path(work) / "dataset.zip"
            schema = Path(work) / "labels.json"
            schema.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")

            with ZipFile(archive, "w") as output:
                for index, page in enumerate(dataset.pages):
                    image = page.image
                    output.write(image.path, "images/" + image.path.name)
                    node = ET.SubElement(
                        root,
                        "image",
                        id=str(index),
                        name=image.path.name,
                        width=str(image.width),
                        height=str(image.height),
                    )

                    for region in page.regions:
                        if region.level in counts:
                            counts[region.level] += 1
                            add_box(node, region, dataset.config.boxes_only)

                output.writestr(
                    "annotations.xml",
                    ET.tostring(root, encoding="utf-8", xml_declaration=True),
                    ZIP_DEFLATED,
                )

            schema.replace(labels_path)
            archive.replace(destination)

        return ExportResult(destination, labels_path, counts)
