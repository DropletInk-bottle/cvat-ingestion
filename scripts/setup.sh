#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null; then
    echo "Install uv first: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi

check_tools() {
    local languages model
    pdfinfo -v >/dev/null 2>&1 || return 1
    pdftoppm -v >/dev/null 2>&1 || return 1
    languages=$(tesseract --list-langs) || return 1
    for model in ben eng; do
        grep -Fxq "$model" <<< "$languages" || return 1
    done
}

if ! check_tools 2>/dev/null; then
    packages=(tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng poppler-utils)
    if ! command -v apt-get >/dev/null; then
        echo "Install Tesseract with ben and eng models and Poppler (pdfinfo, pdftoppm), then rerun setup." >&2
        exit 1
    fi
    apt=(apt-get)
    if (( EUID != 0 )); then
        if ! command -v sudo >/dev/null; then
            echo "Ask an administrator to install: ${packages[*]}" >&2
            exit 1
        fi
        apt=(sudo apt-get)
    fi
    "${apt[@]}" update
    "${apt[@]}" install -y "${packages[@]}"
    if ! check_tools; then
        echo "Check PATH and TESSDATA_PREFIX. Setup needs pdfinfo, pdftoppm and Tesseract with ben and eng." >&2
        exit 1
    fi
fi

uv sync --locked
uv run --locked cvat-ingest --help >/dev/null
echo "Setup complete. Run uv run cvat-ingest --help to get started."
