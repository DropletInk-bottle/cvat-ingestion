lazy from collections.abc import Iterable
lazy from statistics import fmean

lazy from cvat_ingestion.domain.models import AnnotationLevel as Level
lazy from cvat_ingestion.domain.models import (
    Box,
    IngestionError,
    PageImage,
    Region,
    Word,
)


def aggregate(
    words: list[Word],
    text: str,
    level: Level,
    order: int,
    paragraph: int,
    line: int | None = None,
) -> Region:
    box = Box(
        min(w.box.left for w in words),
        min(w.box.top for w in words),
        max(w.box.right for w in words),
        max(w.box.bottom for w in words),
    )

    return Region(
        level, box, text, fmean(w.confidence for w in words), order, paragraph, line
    )


def hierarchy(image: PageImage, words: Iterable[Word]) -> tuple[Region, ...]:
    # Tesseract restarts paragraph and line numbers inside each parent.
    groups: dict[tuple[int, int], dict[int, list[Word]]] = {}

    for word in words:
        if (
            word.box.right > image.width
            or word.box.bottom > image.height
            or not 0 <= word.confidence <= 100
        ):
            raise IngestionError(
                f"Invalid OCR coordinates or confidence on {image.path.name}"
            )

        lines = groups.setdefault((word.block, word.paragraph), {})
        lines.setdefault(word.line, []).append(word)

    regions = []
    word_id = line_id = 0

    for paragraph_id, lines in enumerate(groups.values(), 1):
        texts = []
        paragraph_words = []

        for line in lines.values():
            line_id += 1
            text = " ".join(w.text for w in line)
            texts.append(text)
            paragraph_words.extend(line)

            for word in line:
                word_id += 1
                regions.append(
                    Region(
                        Level.WORD,
                        word.box,
                        word.text,
                        word.confidence,
                        word_id,
                        paragraph_id,
                        line_id,
                    )
                )

            regions.append(
                aggregate(line, text, Level.LINE, line_id, paragraph_id, line_id)
            )

        regions.append(
            aggregate(
                paragraph_words,
                "\n".join(texts),
                Level.PARAGRAPH,
                paragraph_id,
                paragraph_id,
            )
        )

    return tuple(regions)
