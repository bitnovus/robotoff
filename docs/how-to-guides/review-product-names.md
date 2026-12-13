# Review missing product name qualifiers

This prototype compares an English product name with text already extracted
from its selected front photo. It prints a JSON line for each proposed change.
It runs locally, outside the image dispatcher, and never edits Open Food Facts.

## Reproduce the American Heritage example

At revision 6, [product 0171505975824](https://world.openfoodfacts.org/product/0171505975824)
listed **Cream Cheese**. Its [front photo](https://images.openfoodfacts.org/images/products/017/150/597/5824/1.jpg)
reads **American Heritage Light Cream Cheese**. The suggested English name is
**Light Cream Cheese**. The brand stays in its own field.

From the repository root with uv installed, run the offline regression first.

```sh
uv run --frozen --python 3.11 python -m pytest -q tests/unit/prediction/ocr/test_product_name.py
```

To check the live record, download the product and the original front image's
OCR response. The live record may change. If the name was corrected or the
selected front was replaced, the original suggestion should no longer appear.

```sh
work=$(mktemp -d)
mkdir -p "$work/ocr/017/150/597/5824"
agent='Robotoff-prototype/0.1 (github.com/bitnovus/robotoff)'
curl -fsSL -A "$agent" \
  'https://world.openfoodfacts.org/api/v2/product/0171505975824.json?fields=code,brands,product_name,product_name_en,images,rev' \
  -o "$work/product.json"
curl -fsSL -A "$agent" \
  'https://images.openfoodfacts.org/images/products/017/150/597/5824/1.json' \
  -o "$work/ocr/017/150/597/5824/1.json"
uv run --frozen --python 3.11 python -m scripts.ocr.review_product_names \
  "$work/product.json" "$work/ocr"
```

## Review a batch

Pass one compact API response or product object per line. Mirror the
images/products directory under the OCR root using the original image IDs
and a .json extension. Missing files produce diagnostics on stderr.

Version 2 groups horizontal word boxes by vertical center, splits distant
columns and checks size, spacing and overlap across lines. A single aligned
block must contain the brand and the existing English name. Light, Lite,
Unsweetened, Reduced Fat, Low Fat or Fat Free may appear before or after
the name. Without word boxes the original prefix rule still applies.
Check the source photo and product revision before accepting anything.

## Evaluate existing OCR

Run from the repository root with a product JSONL file, a directory of
Vision responses and a new output file. Use product objects directly here,
without the API response wrapper.

```sh
uv run --frozen --python 3.11 python -m scripts.ocr.evaluate_fronts \
  sample.jsonl ocr review.jsonl
```

The report preserves the transcript, reconstructed lines, evidence boxes
(top, left, bottom, right in original pixels) and suggested names. Display
cleanup fixes percent spacing and the contextual typo “fewer calores”.
Those edits never feed back into the input or nutrition fields.
Inspect both review_terms and raw_only_terms. The latter retains signals
from tilted labels and small print. Only suggestions passed the title rule.

### Exploratory sample

In December 2026 we sampled up to 100 results per category from the US
country filter for cheeses, almond milks, yogurts, cream cheeses, soya milks,
milks, iced teas, mayonnaises and peanut butters. We deduplicated by code
and required a brand, English name, selected English front and available
word annotations. English fields sometimes contain other languages.

Across 722 products, 85 distinct product/qualifier pairs appeared in names.
Raw text matched 78, layout matched 69 and their union matched 79.
The union surfaced 49 other pairs absent from the name. Two passed the
stricter rule and had visible Unsweetened wording on their photos,
[Trader Joe's](https://images.openfoodfacts.org/images/products/000/000/053/2143/3.400.jpg)
and [Good & Gather](https://images.openfoodfacts.org/images/products/008/523/936/0064/6.400.jpg).
American Heritage was tested separately.

These are development-sample counts. We tuned on this sample, catalog names
are incomplete and only the two suggestions were checked against photos.
No precision or recall against independent labels has been established.

Product data and OCR excerpts courtesy of [Open Food Facts contributors](https://world.openfoodfacts.org/data)
under the Open Database License.

## Review individual attributes (v3)

Run the same command with `--attributes` to review sweetness, fat wording,
Light/Lite variants and a limited set of English flavors independently.
The default remains the v2 full-title predictor.

```sh
uv run --frozen --python 3.11 python -m scripts.ocr.review_product_names \
  --attributes sample.jsonl ocr > attributes.jsonl
```

Each line is a manual product_attribute prediction. The value is a normalized
descriptor. The data object includes the attribute, existing English name,
brand, product revision, OCR wording and bounding box in original pixels.
Use the barcode, source_image and product_revision to verify the package
before considering any change. These records are never imported automatically.

For example, [Trader Joe's Oat Beverage](https://images.openfoodfacts.org/images/products/000/000/075/0547/13.400.jpg)
at revision 43 produced separate Unsweetened and Vanilla candidates.
Original word boxes must be close to a brand or product token. The rules
suppress familiar synonyms, conflicting candidates and some ingredient or
comparison phrases. They can miss rotated words or distant badges. They can
also pick up a neighboring item, a filling or a topping. No nutrient amount
is calculated and the suggestions do not replace the product name.

### Regression results

In a 722-product development sample and a disjoint 452-product sample, we
reviewed previously flagged product/qualifier pairs against package photos.
Of the original 47 pending pairs, 33 were judged missing and v3 recovered
31. It missed Orgain Unsweetened and Vitasoy Low Fat. Of the 30 pairs in
the second sample, 22 were judged missing and all 22 were recovered.
Neither set triggered the other previously flagged pairs, including two
where the photo was inconclusive. Both sets informed tuning.

The 452-product run emitted 60 suggestions for 53 products, including 24
flavor candidates. Existing labels cover only selected qualifier pairs.
These counts do not measure overall precision, recall or flavor accuracy.
