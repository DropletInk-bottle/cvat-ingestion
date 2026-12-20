# CVAT ingestion

Turn PDFs and images into editable CVAT rectangles with Tesseract. The default
is one box per Bengali word. Select any combination of words, lines and
paragraphs. All three use the same OCR pass.

## Set up

On Debian or Ubuntu (including WSL), install
[uv](https://docs.astral.sh/uv/getting-started/installation/), then run this
from the root of the cloned repository as your regular user.

```sh
./scripts/setup.sh
```

[The setup script](scripts/setup.sh) checks for Tesseract, its Bengali and
English models, and Poppler's `pdfinfo` and `pdftoppm`. If any are missing,
it uses sudo to update the apt package index and install `tesseract-ocr`,
`tesseract-ocr-ben`, `tesseract-ocr-eng` and `poppler-utils`. You can rerun
it without sudo when these tools and models are already available.

uv downloads Python 3.15 if needed and syncs the locked dependencies into
`.venv`. Setup then checks that the CLI starts.

On other systems, install the same tools and models with your package manager,
put the commands on your PATH, then run `uv sync --locked` and
`uv run cvat-ingest --help`.

For additional languages,
install their Tesseract models and use the codes printed by `--list-langs`.
The development environment includes the CLI. For a library-only installation
use `uv sync --locked --no-dev`, or add `--extra cli` for the command.

## Generate annotations

```sh
uv run cvat-ingest manuscript.pdf
uv run cvat-ingest scans/ notes.tiff --lang ben+eng --level all --output review.zip
uv run cvat-ingest page.jpg --level word,line --boxes-only --output boxes.zip
uv run cvat-ingest book.pdf --level paragraph --dpi 300 --psm 3
```

The CLI runs OCR on up to four pages concurrently, limited by the available
CPU count. Set `--workers 2` to reduce memory use or `--workers 1` to run
sequentially. With multiple workers each Tesseract process uses one OpenMP
thread. Progress reports when pages are queued for OCR.

The export preserves argument order even when pages finish out of order. Directories are searched recursively
in sorted path order. Supported inputs are PDF, JPEG, PNG and TIFF, including
multipage TIFF. PDF resolution defaults to 300 DPI. Tesseract segmentation
defaults to 3 (automatic layout). Try 6 for a single uniform text block.

The default output files are `dataset.zip` and `dataset.labels.json`. Reusing
an output path replaces both files. The ZIP contains `annotations.xml` and
`images/page_00000001.png`, etc. These are the exact images used for OCR,
including orientation corrections. Pages with no detections remain in the
dataset and produce warnings.

## Review in CVAT

1. Create a project. In the raw label editor, paste the JSON array from the
   generated `.labels.json` file. For existing projects check the label names,
   rectangle types and attributes first.
2. Choose **Actions → Import dataset**, select **CVAT 1.1** and upload the ZIP.
   [CVAT's import guide](https://docs.cvat.ai/docs/dataset_management/import-datasets/)
   explains why project attributes need to be defined before import.
3. Open the new task and a job. Hide unwanted labels, adjust rectangles and
   edit the `transcription` attribute. Save, export as **CVAT for images 1.1**,
   and check the corrected text and geometry in `annotations.xml`.

For example, a word in the [sample OCR data](tests/fixtures/bengali.tsv)
produces a box with these coordinates and attributes.

```xml
<box label="word" source="auto" occluded="0" xtl="1" ytl="3" xbr="25" ybr="15" z_order="2">
  <attribute name="transcription">আমি</attribute>
  <attribute name="confidence">90.00</attribute>
  <attribute name="reading_order">1</attribute>
  <attribute name="paragraph_id">1</attribute>
  <attribute name="line_id">1</attribute>
</box>
```

IDs restart on each page. Reading order is per level. Line and paragraph
boxes enclose their words and use mean word confidence. Lines join words with
spaces, paragraphs join lines with newlines. CVAT edits are independent across
levels. Editing a word leaves its parent transcriptions unchanged.

Tesseract can miss handwriting. Low-confidence words are retained.
`--boxes-only` clears exported text but still depends on detected words.
Before a large batch, compare correction time and missed words across 10–20
representative pages with and without suggested text.

## Direct upload

Set `CVAT_ACCESS_TOKEN` to a read/write personal access token via your environment or
secret manager. Uploads default to `http://localhost:8080`. For another
server, set `CVAT_URL` to its full URL including the scheme and any custom
port. The `--cvat-url` option overrides `CVAT_URL` for one command.

If you previously used `CVAT_HOST` for uploads, move the server URL to
`CVAT_URL`. The CLI ignores `CVAT_HOST` so CVAT's Docker Compose setup can
use it for the hostname. Use the official SDK matching your server.

```sh
uv run --with cvat-sdk cvat-ingest scans/ --upload --task-name Manuscript
uv run --with cvat-sdk cvat-ingest scans/ --upload --cvat-url https://cvat.example.com
uv run --with cvat-sdk cvat-ingest scans/ --upload --project-id 42 --level all
```

Each upload creates a new task. Standalone tasks get the selected labels
automatically. For an existing project the uploader checks labels and attribute
types first. The ZIP and label file remain available after upload failures.
If an error reports a task link, inspect it before retrying to avoid duplicates.

### Retry a saved export

Use `--upload-only` with one ZIP from a previous run. The CLI reads the
matching labels file beside it (`dataset.zip` uses `dataset.labels.json`).
It skips OCR and export, leaving both files unchanged.

```sh
uv run --with cvat-sdk cvat-ingest --upload-only dataset.zip
uv run --with cvat-sdk cvat-ingest --upload-only review.zip --project-id 42 --task-name Manuscript
```

The task name defaults to the ZIP filename without its extension. This creates
a new task and does not resume a partially uploaded task. Use the same
`--cvat-url` or `CVAT_URL` settings as for `--upload`.

## Python API

```python
from dataclasses import replace
from cvat_ingestion import AnnotationLevel, OCRConfig, Pipeline

pipeline = Pipeline.default()
config = OCRConfig(languages=("ben",), levels=tuple(AnnotationLevel))
with pipeline.process(["manuscript.pdf"], config) as dataset:
    result = pipeline.export(dataset, destination="review.zip")
    blank = replace(dataset, config=replace(config, boxes_only=True))
    pipeline.export(blank, destination="manual.zip")
```

The Python API defaults to one worker. Set `OCRConfig(workers=4)` for parallel
OCR. Custom engines must support concurrent calls on the same instance when
using multiple workers. Progress callbacks run on the calling thread.

Export inside the context while normalized page files exist. The exported
files persist after cleanup. Pass `report=` to receive progress events.
Inject a `CVATUploader(host, token)` from `cvat_ingestion.adapters.upload`
via `Pipeline.default(uploader=...)` to call `pipeline.upload(result, task_name)`.
Other frontends can use the same API. See [adapter protocols](src/cvat_ingestion/application/interfaces.py)
for extending loaders, recognition, export and delivery.

## Development

Run `uv run pytest -q` and `prek run --all-files`. The live PDF test needs
Poppler, Tesseract and the English and Bengali models. Other tests use local
fixtures and simulated CVAT clients. See [AGENTS.md](AGENTS.md) for conventions.
