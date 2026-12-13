"""Emit review candidates from local Open Food Facts product and OCR files."""

import argparse
import sys
from pathlib import Path

import orjson
from openfoodfacts.ocr import OCRParsingException, OCRResult

from robotoff.prediction.ocr.front_attributes import predict_attributes
from robotoff.prediction.ocr.product_name import predict_product_name, selected_front
from robotoff.types import JSONType, Prediction
from robotoff.utils import jsonl_iter


def review_product(
    product: JSONType, ocr_root: Path, *, attributes: bool = False
) -> list[Prediction]:
    """Load only the selected front's OCR from a local image archive."""
    front = selected_front(product)
    if not front:
        return []
    path = (ocr_root / front.lstrip("/")).with_suffix(".json")
    raw = orjson.loads(path.read_bytes())
    ocr = OCRResult.from_json(raw)
    predict = predict_attributes if attributes else predict_product_name
    return predict(product, front, ocr) if ocr else []


def main() -> None:
    """Print JSON Lines to stdout. Never import predictions or edit products."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "products", type=Path, help="Products JSONL or one API response"
    )
    parser.add_argument("ocr_root", type=Path, help="Local images/products directory")
    parser.add_argument(
        "--attributes",
        action="store_true",
        help="Suggest individual attributes instead of a complete name",
    )
    args = parser.parse_args()
    for row in jsonl_iter(args.products):
        product = row.get("product", row)
        if not isinstance(product, dict):
            continue
        try:
            predictions = review_product(
                product, args.ocr_root, attributes=args.attributes
            )
        except (OSError, orjson.JSONDecodeError, OCRParsingException) as exc:
            print(f"Skipping {product.get('code')}: {exc}", file=sys.stderr)
            continue
        for prediction in predictions:
            print(orjson.dumps(prediction.to_dict()).decode())


if __name__ == "__main__":
    main()
