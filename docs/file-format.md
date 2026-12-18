# The `.olabel` file format

This page describes format version 1. The decision and its reasons are in
[ADR-0015](adr/0015-document-file-format.md). The model code is
`src/open_label/document/model.py`; it is the authority when this page and the code differ.

## Container

A `.olabel` file is a ZIP file with these entries:

| Entry | Contents |
| --- | --- |
| `mimetype` | First entry, stored uncompressed: `application/vnd.open-label+zip` |
| `document.json` | The design |
| `assets/<sha256>.<ext>` | Images, SVG files and fonts. `<ext>` is `png`, `jpg`, `svg`, `ttf` or `otf`. |
| `thumbnail.png` | Optional preview. Never read. |

open-label ignores other entries and does not write them back.

## `document.json`

Units: millimetres for lengths, degrees for angles, points for font sizes.

```json
{
  "format": "open-label",
  "format_version": 1,
  "label": { "width": 62.0, "height": 29.0 },
  "sources": [],
  "variables": [],
  "elements": [],
  "assets": [],
  "guides": {
    "vertical": [],
    "horizontal": []
  }
}
```

| Key | Contents |
| --- | --- |
| `label` | Label width and height |
| `sources` | Data sources. Version 1 has `"type": "csv"`: `path` (relative to the document), `absolute_path`, `encoding`, `delimiter`, `has_header` |
| `variables` | `id`, `name`, `provisional` value, and optionally `source` and `column` (set together) |
| `elements` | Elements in stacking order, back to front |
| `assets` | `sha256`, `media_type` and original file `name` of each asset |
| `guides` | Editor guide lines in mm from the label's top-left corner: `vertical` (x positions) and `horizontal` (y positions). Not printed |

### Elements

All elements have `type`, `id`, an optional `name`, and `x`, `y` and `rotation`.
`x` and `y` are the position of the element's top-left corner in its parent. The element
rotates clockwise about that corner. Coordinates of a group's children are relative to
the group.

| `type` | Other keys |
| --- | --- |
| `text` | `width`, `height`, `style` (`family`, `size`, `weight`, `italic`, `color`), `align`, `vertical_align`, `wrap`, `runs` |
| `barcode` | `symbology` (`qr` or `datamatrix`), `data`, `module_size`, `quiet_zone` (in modules, default 4), `error_correction` (QR: `L`, `M`, `Q` or `H`, default `M`), `allow_rectangle` (Data Matrix, default `false`) |
| `image` | `width`, `height`, `asset` (SHA-256 of an entry in `assets`) |
| `shape` | `shape` (`rectangle`, `ellipse` or `polygon`), `width`, `height`, `corner_radius` (rectangle), `sides` (polygon, 3 to 12), `fill`, `stroke` |
| `line` | `dx`, `dy` (the end point, relative to `x`, `y` before rotation), `stroke`, `start_arrow`, `end_arrow`, `arrow_size` |
| `group` | `children` |

A text run is `{"type": "literal", "text": ...}` or `{"type": "variable", "variable": <id>}`.
A run can have a `style` with the keys it changes. Barcode `data` uses the same two part
types, without `style`. A barcode's `x` and `y` are the top-left corner of its quiet zone.

A shape's `fill` has `kind` (`none`, `solid` or `hatch`), `color`, `opacity` (0 to 1) and
`hatch`: `pattern` (`lines`, `cross` or `dots`), `angle`, `spacing` and `width` (line
width or dot diameter). A `stroke` has `width` (0: no outline), `color`, `opacity` and
`pattern` (`solid`, `dashed` or `dotted`). A shape's stroke lies inside its `width` and
`height`. A line's stroke is centred on the line. An arrowhead is `arrow_size` long and as
wide.

An `image` fills its `width` and `height`. Its asset is a PNG, JPEG or SVG image. SVG is
drawn without external resources (ADR-0020).

### Canonical form

open-label writes the same text for the same document: keys in a fixed order, 2-space
indentation, numbers rounded to 4 decimal places, and no keys whose value is empty
(`null`). Two saves of an unchanged document give identical files.

## Versions

Every change to the stored structure increments `format_version`. open-label converts
older files when it opens them, and always writes the newest version. It does not open a
file with a newer version than it knows.

## Readable diffs in Git

`open-label dump FILE` prints `document.json` and one line per asset. To use it for
`git diff`, add this to `.gitattributes` in your repository:

```
*.olabel diff=olabel
```

Then run once:

```sh
git config diff.olabel.textconv "open-label dump"
```
