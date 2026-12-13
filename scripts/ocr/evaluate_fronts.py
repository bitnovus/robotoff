"""Compare qualifier evidence with existing names. No product edits or network."""

import argparse
from collections import Counter
from pathlib import Path

import orjson
from openfoodfacts.ocr import OCRParsingException, OCRResult

from robotoff.prediction.ocr.front_layout import (
    QUALIFIERS,
    clean_line,
    lines,
    normalize,
    prominent,
)
from robotoff.prediction.ocr.product_name import predict_product_name, selected_front
from robotoff.utils import jsonl_iter


def terms(text: str) -> set[str]:
    """Count exact terms once per product, regardless of capitalization."""
    value = " " + normalize(text) + " "
    return {q for q in QUALIFIERS if f" {normalize(q)} " in value}


def main() -> None:
    """Report weak catalog agreement and emit evidence for manual inspection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("products", type=Path)
    parser.add_argument("ocr_root", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    counts: Counter[str] = Counter()
    seen: set[str] = set()
    with args.report.open("x") as report:
        for product in jsonl_iter(args.products):
            front = selected_front(product)
            name = product.get("product_name_en")
            if not front or not name or product["code"] in seen:
                continue
            seen.add(product["code"])
            counts["eligible"] += 1
            path = (args.ocr_root / front.lstrip("/")).with_suffix(".json")
            try:
                ocr = OCRResult.from_json(orjson.loads(path.read_bytes()))
            except (OSError, orjson.JSONDecodeError, OCRParsingException):
                counts["unavailable"] += 1
                continue
            if not ocr or len(ocr.text_annotations) < 2:
                counts["no_words"] += 1
                continue
            rows = lines(ocr)
            raw = terms(ocr.get_text_annotations())
            visual = set().union(*(terms(row.text) for row in prominent(rows)))
            reference = terms(name)
            # Keep the original transcript as a second source for tilted labels.
            counts["combined_matched"] += len((raw | visual) & reference)
            counts["combined_unconfirmed"] += len((raw | visual) - reference)
            counts["evaluated"] += 1
            counts["catalog_terms"] += len(reference)
            for label, found in [("raw", raw), ("layout", visual)]:
                counts[label + "_matched"] += len(found & reference)
                counts[label + "_unconfirmed"] += len(found - reference)
            predictions = predict_product_name(product, front, ocr)
            counts["suggestions"] += len(predictions)
            record = {
                "code": product["code"],
                "front": front,
                "name": name,
                "brand": product.get("brands"),
                "catalog": sorted(reference),
                "raw": sorted(raw),
                "layout": sorted(visual),
                "lines": [clean_line(r.text) for r in rows],
                "raw_text": ocr.get_text_annotations(),
                "raw_only_terms": sorted(raw - visual - reference),
                "review_terms": sorted(visual - reference),
                "evidence": [
                    {"text": r.text, "box": [r.top, r.left, r.bottom, r.right]}
                    for r in prominent(rows)
                    if terms(r.text) - reference
                ],
                "suggestions": [p.value for p in predictions],
            }
            print(orjson.dumps(record).decode(), file=report)
    print(dict(counts))


if __name__ == "__main__":
    main()
