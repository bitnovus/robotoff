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

The title must start with a single known brand, followed by Light, Lite,
Unsweetened, Reduced Fat, Low Fat or Fat Free, then the existing English
name through the end of a line. Line wraps between words are allowed.
This deliberately misses some layouts. OCR order and line breaks can also
mislead the rule. Check the photo and current product revision before using
any suggestion. A bounding box is included when OCR coordinates are available
for the same title. No nutritional values are inferred.

Product data and OCR excerpt courtesy of [Open Food Facts contributors](https://world.openfoodfacts.org/data)
under the Open Database License.
