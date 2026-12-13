"""Reconstruct horizontal front-label text without modifying Vision annotations."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from statistics import median

from openfoodfacts.ocr import OCRResult

QUALIFIERS = ("Light", "Lite", "Unsweetened", "Reduced Fat", "Low Fat", "Fat Free")
CLAIM = re.compile(
    r"\b(than|compare|compared|less|fewer|more|not|contains|per|calories|serving)\b"
)


def normalize(text: str) -> str:
    """Normalize display variants without guessing unknown letters or quantities."""
    text = text.replace("®", "")
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    text = re.sub(r"[‐‑–-]", " ", text)
    return " ".join(text.split())


def clean_line(text: str) -> str:
    """Fix spacing and one contextual typo for review only, never numeric values."""
    text = re.sub(r"(?<=\d)\s+%", "%", text)
    return re.sub(
        r"\b(fewer|less) calores\b",
        lambda m: m.group(1) + (" CALORIES" if m.group().isupper() else " calories"),
        text,
        flags=re.I,
    )


@dataclass(frozen=True)
class Span:
    text: str
    top: int
    left: int
    bottom: int
    right: int

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> float:
        return (self.top + self.bottom) / 2


def combine(parts: list[Span], separator: str = " ") -> Span:
    return Span(
        separator.join(p.text for p in parts),
        min(p.top for p in parts),
        min(p.left for p in parts),
        max(p.bottom for p in parts),
        max(p.right for p in parts),
    )


def lines(ocr: OCRResult) -> list[Span]:
    """Sort word boxes into rows, splitting widely spaced columns."""
    words = []
    for item in ocr.text_annotations[1:]:
        points = item.bounding_poly.vertices
        if len(points) != 4 or not item.text.strip():
            continue
        dx = points[1][0] - points[0][0]
        dy = points[1][1] - points[0][1]
        if dx <= 0 or abs(dy) > dx * 0.4:
            continue
        xs, ys = zip(*points, strict=True)
        if min(ys) < max(ys):
            words.append(Span(item.text, min(ys), min(xs), max(ys), max(xs)))
    result = []
    row: list[Span] = []

    def flush() -> None:
        group: list[Span] = []
        for word in sorted(row, key=lambda w: w.left):
            if group and word.left - group[-1].right > 1.6 * max(
                word.height, group[-1].height
            ):
                result.append(combine(group))
                group = []
            group.append(word)
        if group:
            result.append(combine(group))

    for word in sorted(words, key=lambda w: (w.center, w.left)):
        if row and word.center - row[0].center > 0.45 * min(word.height, row[0].height):
            flush()
            row = []
        row.append(word)
    flush()
    return result


def prominent(rows: list[Span]) -> Iterator[Span]:
    """Keep prominent non-claim lines, with a relative floor for fine print."""
    if not rows:
        return
    floor = max(
        0.18 * max(r.height for r in rows), 0.65 * median(r.height for r in rows)
    )
    for row in rows:
        key = normalize(row.text)
        # A small standalone badge may sit below an oversized wordmark.
        badge = key in {q.casefold() for q in QUALIFIERS}
        if (row.height >= floor or badge) and not CLAIM.search(key):
            yield row


def adjacent(first: Span, second: Span) -> bool:
    """Check vertical spacing, type size and horizontal overlap."""
    size = max(first.height, second.height)
    return (
        min(first.height, second.height) >= size * 0.35
        and (
            min(first.height, second.height) >= size * 0.5
            or abs((first.left + first.right) - (second.left + second.right)) <= size
        )
        and -0.4 * size <= second.top - first.bottom <= 1.65 * size
        and min(first.right, second.right) > max(first.left, second.left)
    )


def title_block(rows: list[Span], brand: str, name: str) -> tuple[str, Span] | None:
    """Match an entire brand, qualifier and name within one aligned block."""
    allowed = set(prominent(rows))
    targets = {normalize(f"{brand} {q} {name}"): q for q in QUALIFIERS}
    targets.update({normalize(f"{brand} {name} {q}"): q for q in QUALIFIERS})
    matches = []
    for start, row in enumerate(rows):
        if row not in allowed:
            continue
        block: list[Span] = []
        for part in rows[start : start + 7]:
            if block and min(block[-1].right, part.right) <= max(
                block[-1].left, part.left
            ):
                continue
            if part not in allowed or (block and not adjacent(block[-1], part)):
                break
            block.append(part)
            key = normalize(" ".join(p.text for p in block))
            if key in targets:
                if (
                    start
                    and adjacent(rows[start - 1], row)
                    and CLAIM.search(normalize(rows[start - 1].text))
                ):
                    break
                matches.append((targets[key], combine(block, "\n")))
                break
            if not any(t.startswith(key + " ") for t in targets):
                break
    return matches[0] if len(matches) == 1 else None
