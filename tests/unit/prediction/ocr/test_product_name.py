"""Offline regression tests for review-only front title suggestions."""

from pathlib import Path

import orjson
import pytest
from openfoodfacts.ocr import OCRResult

from robotoff.prediction.ocr.front_layout import clean_line, normalize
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


def layout(words: list[tuple[str, int, int, int, int]], raw: str = TITLE) -> OCRResult:
    """Supply an independent transcript and intentionally unordered word boxes."""
    response = annotation(raw)
    for text, x, y, w, h in reversed(words):
        response["textAnnotations"].append(
            {
                "description": text,
                "boundingPoly": {
                    "vertices": [
                        {"x": a, "y": b}
                        for a, b in [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                    ]
                },
            }
        )
    return OCRResult(response)


# Rounded geometry from the public American Heritage front photo.
WORDS = [
    ("AMERICAN", 210, 528, 138, 22),
    ("HERITAGE", 206, 548, 149, 24),
    ("LIGHT", 245, 604, 73, 24),
    ("CREAM", 191, 629, 82, 24),
    ("CHEESE", 282, 632, 81, 23),
]


def test_layout_recovers_title_without_rewriting_ocr() -> None:
    raw = "50% LESS FAT\n" + TITLE
    ocr = layout(
        WORDS
        + [
            ("50%", 193, 666, 19, 12),
            ("LESS", 214, 666, 24, 12),
            ("FAT", 239, 666, 17, 13),
        ],
        raw,
    )
    (prediction,) = predict_product_name(PRODUCT, FRONT, ocr)
    assert prediction.value == "Light Cream Cheese"
    assert prediction.data["text"] == TITLE
    assert prediction.data["bounding_box_absolute"] == (528, 191, 655, 363)
    assert ocr.get_text_annotations() == prediction.data["raw_text"] == raw


@pytest.mark.parametrize(
    "badge",
    [
        ("LIGHT", 600, 604, 73, 24),
        ("LIGHT", 245, 604, 73, 5),
        ("LIGHT", 245, 100, 73, 24),
        ("NOT LIGHT", 230, 604, 95, 24),
    ],
)
def test_invalid_geometry_or_claim_vetoes_text_match(
    badge: tuple[str, int, int, int, int],
) -> None:
    assert not predict_product_name(
        PRODUCT, FRONT, layout(WORDS[:2] + [badge] + WORDS[3:])
    )


def test_duplicate_blocks_are_ambiguous() -> None:
    second = [(t, x, y + 300, w, h) for t, x, y, w, h in WORDS]
    assert not predict_product_name(PRODUCT, FRONT, layout(WORDS + second))


def test_trader_joes_suffix() -> None:
    # Open Food Facts 00532143, image 3. A side mark sits outside the title.
    ocr = layout(
        [
            ("TRADER JOE'S®", 432, 196, 298, 34),
            ("P", 1154, 239, 74, 80),
            ("ALMOND", 324, 274, 523, 90),
            ("beverage", 460, 393, 260, 66),
            ("UNSWEETENED", 445, 527, 290, 31),
            ("ORIGINAL", 499, 568, 190, 29),
        ],
        "Trader Joe's Almond beverage Unsweetened Original",
    )
    product = PRODUCT | {
        "brands": "Trader Joe’s",
        "product_name_en": "Almond beverage",
        "code": "00532143",
        "images": {"front_en": {"imgid": "3"}},
    }
    (prediction,) = predict_product_name(product, "/000/000/053/2143/3.jpg", ocr)
    assert prediction.value == "Unsweetened Almond beverage"
    assert prediction.automatic_processing is False


def test_review_cleanup() -> None:
    assert clean_line("40 % FEWER CALORES") == "40% FEWER CALORIES"
    assert clean_line("CALORES 40 g") == "CALORES 40 g"
    assert normalize("LOW‑FAT") == "low fat"
