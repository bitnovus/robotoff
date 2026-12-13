"""Review candidates for individual attributes on English product fronts."""

import re
from collections import defaultdict
from collections.abc import Iterator
from difflib import SequenceMatcher

from openfoodfacts.ocr import OCRResult

from robotoff.prediction.ocr.front_layout import Span, combine, normalize
from robotoff.prediction.ocr.product_name import selected_front
from robotoff.types import JSONType, Prediction, PredictionType

# Match explicit label wording only. Zero sugar does not imply unsweetened.
VOCABULARY: dict[str, dict[str, tuple[str, ...]]] = {
    "sweetness": {
        "Unsweetened": ("unsweetened", "unsweet"),
        "Sweetened": ("sweetened",),
    },
    "fat": {
        "Fat Free": ("fat free", "fatfree", "nonfat", "non fat"),
        "Low Fat": ("low fat", "lowfat"),
        "Reduced Fat": ("reduced fat", "reducedfat"),
    },
    "variant": {"Light": ("light", "lite")},
    "flavor": {
        v: (v.lower(),)
        for v in (
            "Vanilla",
            "Chocolate",
            "Strawberry",
            "Blueberry",
            "Raspberry",
            "Peach",
            "Plain",
            "Caramel",
            "Banana",
            "Lemon",
            "Cinnamon",
            "Mint",
            "Mocha",
            "Maple",
            "Mango",
            "Cherry",
        )
    },
}
ALIASES = {
    alias: (key, value)
    for key, values in VOCABULARY.items()
    for value, aliases in values.items()
    for alias in aliases
}
OTHER_FAT = re.compile(
    r"\b(?:whole milk|full fat|less fat|skim(?:med)?)\b|\b[012](?:\.0)?\s*%"
)
NEGATIVE = re.compile(
    r"\b(?:not(?: a)?|no|than(?: our)?|compared to|unlike|without|try|also available in|contains no)$"
)
GENERIC = {
    "ice",
    "bars",
    "bar",
    "milk",
    "cream",
    "cheese",
    "yogurt",
    "organic",
    "original",
    "free",
    "the",
    "and",
    "with",
    "natural",
    "fat",
    "food",
    "drink",
    "beverage",
}


def tokens(text: str) -> list[str]:
    return re.findall(r"[\w']+", normalize(text))


def words(ocr: OCRResult) -> list[Span]:
    """Use Vision reading order and retain word coordinates, including side strips."""
    result = []
    for word in ocr.text_annotations[1:]:
        if word.text.casefold() in {"ingredients:", "ingredients"} and re.search(
            r"\bingredients\s*:", ocr.get_text_annotations(), re.I
        ):
            break
        points = word.bounding_poly.vertices
        if len(points) != 4 or not tokens(word.text):
            continue
        xs, ys = zip(*points, strict=True)
        if min(xs) < max(xs) and min(ys) < max(ys):
            result.append(Span(word.text, min(ys), min(xs), max(ys), max(xs)))
    return result


def nearby(a: Span, b: Span) -> bool:
    """Reject text in another column or far from the product identity."""
    gap_x = max(a.left - b.right, b.left - a.right, 0)
    gap_y = max(a.top - b.bottom, b.top - a.bottom, 0)
    size = max(a.height, b.height)
    return gap_x <= 2 * size and gap_y <= 6 * size


def aligned(a: Span, b: Span) -> bool:
    """Allow distant badges only when they share a column with an anchor."""
    if min(a.right, b.right) > max(a.left, b.left):
        return abs(a.center - b.center) <= 15 * max(a.height, b.height)
    return (
        nearby(a, b)
        and abs(a.center - b.center) <= 2 * max(a.height, b.height)
        and max(a.left - b.right, b.left - a.right) <= max(a.height, b.height)
    )


def mentions(parts: list[Span]) -> Iterator[tuple[str, str, Span]]:
    """Find supported phrases without crossing remote boxes or comparison clauses."""
    for i, word in enumerate(parts):
        before = " ".join(tokens(" ".join(p.text for p in parts[max(0, i - 4) : i])))
        if NEGATIVE.search(before):
            continue
        for width in (1, 2):
            block = parts[i : i + width]
            if (
                len(block) != width
                or not nearby(word, block[-1])
                or abs(word.center - block[-1].center)
                > 2 * max(word.height, block[-1].height)
            ):
                continue
            phrase = " ".join(tokens(" ".join(p.text for p in block)))
            if phrase not in ALIASES:
                continue
            attribute, value = ALIASES[phrase]
            after = " ".join(
                tokens(" ".join(p.text for p in parts[i + width : i + width + 3]))
            )
            if attribute == "flavor" and (
                re.match(
                    r"(?:chips|extract|pieces|chunks|syrup|finish|juice|concentrate|swirls|flavored swirls)\b",
                    after,
                )
                or re.search(
                    r"\b(?:covered in|dipped in(?: milk)?|mixed berry|notes of|with milk)$",
                    before,
                )
            ):
                continue
            yield attribute, value, combine(block)


def existing_attributes(name: str, brand: str) -> set[str]:
    """Suppress synonyms and likely spelling repairs, which need separate review."""
    catalog = " " + " ".join(tokens(name + " " + brand)) + " "
    blocked = {key for alias, (key, _) in ALIASES.items() if f" {alias} " in catalog}
    if OTHER_FAT.search(normalize(name)):
        blocked.add("fat")
    for word in tokens(name):
        if len(word) >= 7:
            for alias, (key, _) in ALIASES.items():
                if (
                    len(alias) >= 7
                    and SequenceMatcher(None, word, alias).ratio() >= 0.92
                ):
                    blocked.add(key)
    return blocked


def predict_attributes(
    product: JSONType, source_image: str, ocr: OCRResult
) -> list[Prediction]:
    """Return at most one evidence-backed suggestion per unambiguous attribute."""
    if not source_image or source_image != selected_front(product):
        return []
    name, brand = product.get("product_name_en"), product.get("brands")
    if (
        not isinstance(name, str)
        or not isinstance(brand, str)
        or not name.strip()
        or not brand.strip()
    ):
        return []
    raw = ocr.get_text_annotations()
    if re.search(r"\b(nutrition facts|ingredients)\b", raw, re.I) and re.search(
        r"\b(serving size|daily value|servings per container)\b", raw, re.I
    ):
        return []
    parts = words(ocr)
    # Vision may pack an entire line into one box. Don't infer a region
    # from the page transcript or from an ingredient panel alone.
    if not parts:
        return []
    known = {t for t in tokens(brand) if len(t) >= 3 and t not in GENERIC}
    known.update(t for t in tokens(name) if len(t) >= 3 and t not in GENERIC)
    known.difference_update(t for alias in ALIASES for t in alias.split())
    anchors = [p for p in parts if known.intersection(tokens(p.text))]
    if not anchors:
        return []
    blocked = existing_attributes(name, brand)
    if re.search(
        r"\b(?:assort(?:ed|ment)?|variety pack|mixed berry vanilla)\b", normalize(raw)
    ):
        blocked.add("flavor")
    found: dict[str, dict[str, Span]] = defaultdict(dict)
    for key, value, span in mentions(parts):
        if key in blocked or not any(aligned(span, a) for a in anchors):
            continue
        # Repeated words can occur in the ingredients and the main title.
        previous = found[key].get(value)
        if previous is None or span.height > previous.height:
            found[key][value] = span
    result = []
    for key, candidates in found.items():
        if len(candidates) != 1:
            continue
        value, span = next(iter(candidates.items()))
        result.append(
            Prediction(
                type=PredictionType.product_attribute,
                barcode=product["code"],
                source_image=source_image,
                predictor="front_attributes",
                predictor_version="3",
                automatic_processing=False,
                value=value,
                data={
                    "attribute": key,
                    "product_name_en": name,
                    "brands": brand,
                    "product_revision": product.get("rev"),
                    "text": span.text,
                    "bounding_box_absolute": (
                        span.top,
                        span.left,
                        span.bottom,
                        span.right,
                    ),
                },
            )
        )
    return result
