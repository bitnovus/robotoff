"""Review-only English product name suggestions from selected front images."""

import re

from openfoodfacts.ocr import OCRResult

from robotoff.off import generate_image_path
from robotoff.types import (
    JSONType,
    Prediction,
    PredictionType,
    ProductIdentifier,
    ServerType,
)

# Keep distinct package wording, even when search treats two terms as synonyms.
QUALIFIERS = ("Light", "Lite", "Unsweetened", "Reduced Fat", "Low Fat", "Fat Free")
QUALIFIED = re.compile(
    r"\b(light|lite|unsweetened|sweetened|original|regular|full|reduced|low|free|"
    r"nonfat|skim|whole|zero)\b",
    re.IGNORECASE,
)


def selected_front(product: JSONType) -> str | None:
    """Return the original image path for the English front, never a back label."""
    code = product.get("code")
    images = product.get("images")
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{8,14}", code):
        return None
    if not isinstance(images, dict) or not isinstance(images.get("front_en"), dict):
        return None
    image_id = str(images["front_en"].get("imgid"))
    if not re.fullmatch(r"[1-9][0-9]*", image_id):
        return None
    return generate_image_path(ProductIdentifier(code, ServerType.off), image_id)


def _phrase(text: str) -> str:
    """Allow line wraps between words while matching punctuation literally."""
    return r"\s+".join(re.escape(word) for word in text.split())


def predict_product_name(
    product: JSONType, source_image: str, ocr: OCRResult
) -> list[Prediction]:
    """Suggest one missing prefix when the front title confirms brand and name.

    This predictor requires the existing product record. It is deliberately
    separate from the image-only dispatcher and never schedules an update.
    """
    front = selected_front(product)
    if not front or source_image != front:
        return []
    name = product.get("product_name_en")
    brand = product.get("brands")
    if not isinstance(brand, str) or not isinstance(name, str):
        return []
    name, brand = name.strip(), brand.strip()
    if not name or not brand or "," in brand or QUALIFIED.search(name):
        return []
    text = ocr.get_text_annotations() or ocr.get_full_text()
    # Only accept a complete title at the start of the label. A comparison
    # such as "fewer calories than regular cream cheese" is not a title.
    prefixes = "|".join(_phrase(term) for term in QUALIFIERS)
    match = re.match(
        rf"\s*{_phrase(brand)}\s+(?P<prefix>{prefixes})\s+{_phrase(name)}[ \t]*$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if not match:
        return []
    prefix = " ".join(match["prefix"].split()).title()
    data: JSONType = {
        "field": "product_name_en",
        "previous_value": name,
        "text": match.group().strip(),
        "product_revision": product.get("rev"),
    }
    # Bounding boxes use offsets into continuous text, not the newline-based
    # annotations. Only attach a box when the same title starts both streams.
    continuous = ocr.get_full_text_contiguous()
    title = re.match(rf"\s*{_phrase(match.group())}(?=\s|$)", continuous, re.IGNORECASE)
    if title:
        box = ocr.get_match_bounding_box(title.start(), title.end(), raises=False)
        if box is not None:
            data["bounding_box_absolute"] = box
    return [
        Prediction(
            type=PredictionType.product_name,
            barcode=product["code"],
            source_image=front,
            predictor="front_title",
            predictor_version="1",
            automatic_processing=False,
            value=f"{prefix} {name}",
            data=data,
        )
    ]
