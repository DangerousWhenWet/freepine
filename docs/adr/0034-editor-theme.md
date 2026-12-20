# ADR-0034: Shared inspector theme

- Status: Accepted
- Refines: [ADR-0004](0004-direct-editing-and-persistent-properties-panel.md)
- Source: #194, #207 and #211

## Context

Users edit a label, its elements and its data in one docked inspector. The
maintainer selected Compact B and approved the compact text controls. The
other panels need the same dimensions and visual cues.

## Decision

Keep the editor theme in `src/open_label/theme.py`. Define CSS variables for
roles such as text, border, focus and linked data. Keep those values separate
from the rules that apply them to controls. Scope the rules to the inspector.
Use the shared helpers for controls, section headings and field bindings.
The app ships one theme. It has no theme setting.

Use 30 px single-line controls with 13 px text. Use 12 px supporting text,
14 px headings and a 4 px spacing unit. Let multiline inputs grow.
Use short inline labels for coordinates. Put longer captions above the input.
Keep accessible names when a visible caption is abbreviated.

Put content and type-specific controls before position and size. Keep the
same order for keyboard navigation. Distinguish linked fields from literal
text with a braces icon and a contrasting fill. Reserve that cue for actual
bindings. Keep the Data panel's editable field definitions distinct.

## Consequences

Change the CSS variables to try a palette or density. Test keyboard focus,
contrast, multiline editing, long values and the inspector at both 960 and
1366 CSS pixels. Check the Quasar selectors when upgrading NiceGUI.

Keep editor styling out of the document, the label scene, previews and
printer output. A theme change must leave the label unchanged.

## Alternatives

Styles on each widget make a palette change hard to review. Global Quasar
overrides also affect dialogs and other controls outside this decision.
