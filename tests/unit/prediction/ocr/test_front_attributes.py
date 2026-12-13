"""Attribute evidence, location, conflict handling and offline CLI tests."""

from pathlib import Path

import orjson
import pytest
from openfoodfacts.ocr import OCRResult

from robotoff.prediction.ocr.front_attributes import predict_attributes
from robotoff.types import PredictionType
from scripts.ocr.review_product_names import review_product

from .test_product_name import FRONT, PRODUCT, WORDS, annotation, layout


def label(text: str) -> OCRResult:
    """Stack words on the same package, in reading order."""
    ocr = layout(
        [(word, 20, i * 22, 100, 20) for i, word in enumerate(text.split())], text
    )
    ocr.text_annotations[1:] = reversed(ocr.text_annotations[1:])
    return ocr


def test_oat_beverage(tmp_path: Path) -> None:
    # Open Food Facts 00750547, photo 13, abbreviated transcript.
    product = PRODUCT | {
        "code": "00750547",
        "brands": "Trader Joe's",
        "product_name_en": "Oat Beverage",
        "images": {"front_en": {"imgid": "13"}},
    }
    path = tmp_path / "000/000/075/0547/13.json"
    path.parent.mkdir(parents=True)
    text = "TRADER JOE'S OAT BEVERAGE UNSWEETENED VANILLA"
    data = annotation(text)
    for w in text.split():
        data["textAnnotations"].extend(annotation(w)["textAnnotations"])
    path.write_bytes(orjson.dumps({"responses": [data]}))
    hits = review_product(product, tmp_path, attributes=True)
    assert {p.data["attribute"]: p.value for p in hits} == {
        "sweetness": "Unsweetened",
        "flavor": "Vanilla",
    }
    for p in hits:
        assert p.type is PredictionType.product_attribute
        assert p.automatic_processing is False
        assert p.data["text"] == str(p.value).upper()
        assert p.source_image == "/000/000/075/0547/13.jpg"
    assert not review_product(product, tmp_path)


def test_american_heritage_word_region() -> None:
    (prediction,) = predict_attributes(PRODUCT, FRONT, layout(WORDS))
    assert prediction.value == "Light"
    assert prediction.data["bounding_box_absolute"] == (604, 245, 628, 318)
    assert prediction.data["text"] == "LIGHT"
    assert prediction.data["product_revision"] == 6


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("NONFAT", "Fat Free"),
        ("LOW FAT", "Low Fat"),
        ("Lowfat", "Low Fat"),
        ("Reduced-Fat", "Reduced Fat"),
        ("UNSWEET", "Unsweetened"),
        ("Lite", "Light"),
        ("Vanilla Vanilla", "Vanilla"),
    ],
)
def test_normalization(text: str, expected: str) -> None:
    hits = predict_attributes(PRODUCT, FRONT, label("American Heritage " + text))
    assert [p.value for p in hits] == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "Not Light",
        "Fewer calories than Light",
        "Zero Sugar",
        "Sweetened Unsweetened",
        "Vanilla Strawberry",
        "Low Fat Fat Free",
        "Lemon Juice",
        "Caramel finish",
        "Vanilla Extract",
        "Ingredients: Sugar Chocolate",
        "Nutrition Facts Serving Size Low Fat",
    ],
)
def test_ambiguous_or_unrelated(text: str) -> None:
    ocr = label("American Heritage " + text)
    assert predict_attributes(PRODUCT, FRONT, ocr) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("Unsweet Milk", "Unsweetened"),
        ("Nonfat Milk", "Fat Free"),
        ("2% Milk", "Reduced Fat"),
        ("Whole Milk", "Low Fat"),
        ("Unswetened Almond", "Unsweetened"),
    ],
)
def test_known_variant(name: str, value: str) -> None:
    assert not predict_attributes(
        PRODUCT | {"product_name_en": name}, FRONT, label("American Heritage " + value)
    )


def test_identity_and_geometry() -> None:
    assert not predict_attributes(PRODUCT, FRONT, label("Other Brand Light"))
    assert not predict_attributes(
        PRODUCT, FRONT, layout([("American", 0, 0, 100, 24), ("Light", 450, 0, 85, 25)])
    )
    assert not predict_attributes(
        PRODUCT, FRONT, OCRResult(annotation("American Heritage Light"))
    )
    assert not predict_attributes(
        PRODUCT, FRONT.replace("1.jpg", "2.jpg"), layout(WORDS)
    )


def test_independent_attributes_and_deduplication() -> None:
    ocr = layout(
        [
            ("American", 0, 0, 100, 20),
            ("Vanilla", 0, 25, 100, 30),
            ("Vanilla", 0, 65, 100, 10),
            ("Unsweetened", 0, 80, 100, 20),
        ]
    )
    hits = predict_attributes(
        PRODUCT | {"product_name_en": "Unsweet Cream Cheese"}, FRONT, ocr
    )
    assert len(hits) == 1 and hits[0].value == "Vanilla"
    assert hits[0].data["bounding_box_absolute"] == (25, 0, 55, 100)


def test_brand_is_not_a_missing_variant() -> None:
    product = PRODUCT | {"brands": "American Light"}
    assert not predict_attributes(product, FRONT, label("American Light Cream Cheese"))
