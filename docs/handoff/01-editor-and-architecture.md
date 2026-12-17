# Editor and application structure

Read 00-decisions.md first. Class names and boundaries below are proposals for implementing the confirmed behavior.

## Editing contract

A single click selects an object. Double-clicking text puts the caret on the label. The user can select a word and format it without opening a dialog. Provide rulers, guides, snapping, alignment, grouping, zoom and keyboard shortcuts. Preserve selection when the user changes a property.

| Selection | Properties panel |
| --- | --- |
| Any object | Position, size, scale, rotation and potentially stacking controls |
| Text box | Wrapping, alignment and typography |
| Inline selection | Character formatting for selected runs |
| Variable token | Source, column, provisional value, display format and link to the manager |
| Barcode | Symbology, content binding, dimensions, quiet zones and validation |
| Table | Row and column sizes, cell borders and alignment |

The panel stays available during direct editing. A toolbar entry and a binding-specific shortcut should reach the same Dynamic Data Manager. Keep changes to a shared definition visibly distinct from formatting one occurrence.

## Proposed responsibilities

- Presentation handles gestures, canvas overlays, toolbars and the inspector. Keep raw mouse movement local. Submit a completed edit once.
- Application services coordinate DocumentSession, command history, data refresh and print jobs. Keep selection and zoom separate from saved label geometry.
- LabelDocument owns geometry, ordered elements, source definitions, variables and counter definitions. No canvas objects, OS handles or live database sessions belong in the saved model.
- Infrastructure implements file storage, data connectors, font discovery, barcode encoders and print adapters. The core can be exercised without starting a webview.

Use Composite for nested groups and Command for reversible editing. Adapter fits printer and source boundaries. Strategy is a candidate for interchangeable encoders. A single library may implement multiple strategies.

## Proposed model and tests

Use stable element IDs and parent-relative geometry. Derive stacking order from sibling order. Prevent cycles. Grouping and ungrouping should preserve world positions and restore previous order on undo. Test nested rotations and nonuniform scaling, particularly for barcodes.

Represent a text box as a sequence of literal and variable runs with optional style overrides. A bold “Part Number:” and an unbolded PartNumber token share a baseline and wrap together. Treat the token as one editable reference. Resolve its display value without rewriting the saved text. Defer full word-processing features.

Treat TableElement as structured rows, columns and cells. Changing a column width realigns the entire column. Test a shipping checklist with fixed rows and data-bound cells. Merging and repeating rows remain outside the initial commitment.

Coalesce a drag into one command. Cancelled drags leave no history entry. Test undo across move, grouping, formatting, token insertion and variable rebinding. Decide typing coalescence, history limits and session recovery before promising unlimited persistence.
