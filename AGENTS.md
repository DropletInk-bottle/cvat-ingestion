# Repository Guidelines

## Project Structure & Module Organization

This project generates editable OCR annotations from PDFs and images,
starting with Bengali text and CVAT for images 1.1.

Organize the Python package under `src/cvat_ingestion/`:

- `domain/` holds data models, configuration, and exceptions.
- `application/` coordinates processing, annotation hierarchy, and export.
- `adapters/` implements document loaders, OCR engines, exporters, and upload clients.
- `frontends/cli/` handles arguments, environment variables, and terminal output.

## Architecture Guidelines

Keep the core independent of frontend frameworks and export formats.
Expose a typed Python API that the CLI and future web frontends can share.
Define integration contracts using Python protocols and inject adapters
into application services. Return structured results, errors, and progress events.

Run OCR once per page. Preserve word, line, and paragraph relationships
so callers can export any combination of levels. Default to word boxes.

## Build, Test, and Development Commands

Use **Python 3.15** and `uv`. Install Tesseract and the required language
data separately. Bengali uses the language code `ben`.

Run `uv sync --locked` from the repository root. Install the pre-commit
hook once per clone with `uv tool install prek` and `prek install`.
Run `prek run --all-files` to check the repository manually.

GitHub Actions runs the same checks on pushes and pull requests.

- `uv run --locked ty check` checks types.
- `uv run --locked ruff format --check .` verifies formatting.
- `uv run --locked ruff check .` runs the linter.

After editing, run `uv run --locked ruff check --fix .` followed by
`uv run --locked ruff format .`. Run tests with `uv run pytest`.

## Coding Style & Naming Conventions

Follow PEP 8, use four-space indentation, and annotate public interfaces.
Use absolute imports at module scope. Use Python 3.15 lazy imports for
dependencies first used after module initialization.
Separate logical steps within
functions and tests with blank lines.
Prefer `TypedDict` for dictionaries with a known set of fields.
Use `snake_case` for modules, functions, and variables, `PascalCase` for
classes, and `UPPER_CASE` for constants.

## Testing Guidelines

Use pytest. Name files `test_<module>.py` and functions `test_<behavior>`.
Place tests in `tests/unit/` and `tests/integration/`. Store small, anonymized
samples in `tests/fixtures/`. Use test doubles for external services in unit tests.

Cover bounding boxes, hierarchy, Bengali Unicode, CVAT import compatibility,
and error handling. Add regression tests for bug fixes.

## Commit & Pull Request Guidelines

Use concise, imperative commit messages such as
`Add paragraph-level annotation export`. Keep changes focused. Include a
summary, relevant issue links, and test results in pull requests. Provide
sample output when annotation behavior changes.

## Security & Configuration

Supply CVAT settings through `CVAT_HOST` and `CVAT_ACCESS_TOKEN`.
Keep credentials, sensitive documents, and generated datasets out of Git.
