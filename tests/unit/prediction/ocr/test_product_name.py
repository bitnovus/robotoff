"""Offline regression tests for review-only front title suggestions."""

from pathlib import Path

import orjson
import pytest
from openfoodfacts.ocr import OCRResult

from robotoff.prediction.ocr.product_name import predict_product_name
from robotoff.types import JSONType, PredictionType
from scripts.ocr.review_product_names import review_product

# Open Food Facts contributors, product 0171505975824 revision 6, image 1.
PRODUCT: JSONType = {
    "code": "0171505975824",
    "brands": "American Heritage",
    "product_name_en": "Cream Cheese",
    "images": {"front_en": {"imgid": "1"}},
    "rev": 6,
}
FRONT = "/017/150/597/5824/1.jpg"
TITLE = "AMERICAN\nHERITAGE\nLIGHT\nCREAM CHEESE"


def annotation(text: str) -> JSONType:
    return {
        "textAnnotations": [
            {
                "locale": "en",
                "description": text,
                "boundingPoly": {
                    "vertices": [
                        {"x": x, "y": y}
                        for x, y in [(0, 0), (100, 0), (100, 100), (0, 100)]
                    ]
                },
            }
        ]
    }


def test_american_heritage(tmp_path: Path) -> None:
    path = tmp_path / "017/150/597/5824/1.json"
    path.parent.mkdir(parents=True)
    response = annotation(TITLE + "\n50% LESS FAT&40% FEWER CALORES")
    path.write_bytes(orjson.dumps({"responses": [response]}))
    product = PRODUCT.copy()
    (prediction,) = review_product(product, tmp_path)
    assert product == PRODUCT
    assert prediction.type == PredictionType.product_name
    assert prediction.value == "Light Cream Cheese"
    assert prediction.barcode == "0171505975824"
    assert prediction.source_image == FRONT
    assert prediction.automatic_processing is False
    assert prediction.data == {
        "field": "product_name_en",
        "previous_value": "Cream Cheese",
        "text": TITLE,
        "product_revision": 6,
    }
    product["product_name_en"] = prediction.value
    assert review_product(product, tmp_path) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        "American Heritage Cream Cheese\nLight",
        "American Heritage Light Cream Cheese Dip",
        "Other Brand Light Cream Cheese",
        "Compare to\nAmerican Heritage Light Cream Cheese",
        "American Heritage 50% less fat than Light Cream Cheese",
        "American Heritage Spicy Cream Cheese",
        "American Heritage Not Light Cream Cheese",
    ],
)
def test_insufficient_evidence(text: str) -> None:
    assert predict_product_name(PRODUCT, FRONT, OCRResult(annotation(text))) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"code": "0171505975825"},
        {"images": {"front_en": {"imgid": 2}}},
        {"images": {"nutrition_en": {"imgid": 1}}},
        {"images": {"front_fr": {"imgid": 1}}},
        {"product_name_en": None},
        {"brands": "American Heritage,Other"},
        {"brands": ""},
        {"code": "../1"},
    ],
)
def test_record_mismatch(changes: JSONType) -> None:
    assert (
        predict_product_name(PRODUCT | changes, FRONT, OCRResult(annotation(TITLE)))
        == []
    )


def test_existing_variant() -> None:
    product = PRODUCT | {"product_name_en": "Regular Cream Cheese"}
    ocr = OCRResult(annotation("American Heritage Light Regular Cream Cheese"))
    assert predict_product_name(product, FRONT, ocr) == []


def test_wrapped_title_and_literal_brand() -> None:
    product = PRODUCT | {"brands": "A+B", "product_name_en": "Almond Milk"}
    ocr = OCRResult(annotation("a+b\nUNSWEETENED ALMOND\nMILK"))
    (prediction,) = predict_product_name(product, FRONT, ocr)
    assert prediction.value == "Unsweetened Almond Milk"
