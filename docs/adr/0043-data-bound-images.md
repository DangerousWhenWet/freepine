# ADR-0043: Images chosen by data

- Status: Accepted
- Date: 2026-12-20
- Source: format review #253
- Refines: [ADR-0020](0020-images-and-svg-drawing.md)

## Context

An image element shows one fixed asset. Labels often need an image that depends on the
record: compliance marks per market, hazard symbols per chemical, a customer logo, a product
photo per article.

Conditional elements (ADR-0040) can show one of a few fixed images. That does not scale to
dozens of symbols, and it cannot work for a photo per product.

The maintainer accepted on 2026-12-20: images embedded in the label and images from a
folder in v1. Images from a database column are deferred, as a low-priority feature after
the first release.

## Decision

### Two kinds of image source

An image element has either a fixed `asset`, as now, or a `source`. The source has a
**name**: an expression (ADR-0040) that gives a name for each record, for example `market`
or `f"{sku}.png"`.

| Kind | Where the image comes from | For |
| --- | --- | --- |
| `embedded` | a set of images stored in the label, each with a name | a fixed set: marks, symbols, logos |
| `folder` | a file in one folder, found by the name | large sets: product photos, catalogs |

### Embedded images

- The source has a map from names to assets: `{"CE": "<sha256>", "UKCA": "<sha256>"}`. The
  assets are stored in the label like other images (ADR-0015).
- In the inspector, **Add images** adds files to the set. Each image gets its file name
  without the extension as its name; the user can rename it.
- A value matches a name without letter case, and with or without a file extension: `ce`,
  `CE` and `CE.svg` all match `CE`.

### Images from a folder

- The source stores the folder: relative to the label when possible, and the absolute path as
  a fallback, as for CSV files (ADR-0015).
- The name is a relative path inside the folder, for example `photos/4711.jpg`. OpenLabel
  refuses a name that is absolute, has a drive or `..`, or that leads outside the folder after
  links are resolved. A crafted data file cannot print an image from elsewhere on the disk.
- Only PNG, JPEG and SVG files are read, with the limits of ADR-0020 (32 MB, 50 megapixels).
- Files are read when they are needed and cached for the job. The cache uses the file's path,
  size and change time.
- The images are not copied into the label.

### Both kinds

- `fit`: how the image fills its box: `contain` (default for a source), `cover` or
  `stretch`. A fixed image keeps its current behaviour, `stretch`, with the aspect ratio
  rules of ADR-0020.
- SVG follows ADR-0020: Skia draws it, with no external resources, and the browser never
  parses it.
- Black-only printers get the same dithering as other images (ADR-0023).
- **Missing image:** a name with no match, a missing file or an unreadable file is missing
  data (ADR-0025). The editor shows a placeholder with the name and the reason. The print
  dialog lists the records. Printing needs **Print anyway**, and prints the box empty.
- The print history (ADR-0036) stores the image name and the SHA-256 of the image used for
  each label. A reprint uses the current file, and warns when its hash differs.

### What the file stores

```json
{"type": "image", "id": "…", "width": 12, "height": 12, "fit": "contain",
 "source": {"kind": "folder", "folder": "photos", "absolute_folder": "/data/labels/photos",
            "name": {"text": "f\"{sku}.jpg\"", "refs": {"sku": "f-sku"}}}}
```

```json
"source": {"kind": "embedded", "images": {"CE": "<sha256>", "UKCA": "<sha256>"},
           "name": {"text": "market", "refs": {"market": "f-market"}}}
```

The model checks that an image element has exactly one of `asset` and `source`.

### Deferred

- Images from a database column (BLOB). Filed as a low-priority issue after the first
  release.

## Consequences

- Marks and symbols per record need one element, not one element per symbol.
- A folder of photos can change without a change to the label. The folder must move with the
  label, as a CSV file does.
- The renderer loads images per record, with a cache. Preflight checks every record's image.

## Alternatives considered

- **Only conditional images (ADR-0040).** Enough for a few symbols, not for catalogs.
- **Copy folder images into the label.** Self-contained, but the label grows with the catalog,
  and a photo update needs a label update.
- **Allow any path from data.** A data file could make the label print any image file that the
  user can read.
- **Images from a database column now.** Large rows and slower queries. The maintainer
  deferred it.
