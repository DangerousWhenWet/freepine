"""Compact B controls for the editor. No styles here apply to the label scene."""

from nicegui import ui

# Only the values change between palettes. Scope them to the inspector so another
# surface can use the same control rules with different values.
COMPACT = """
.ol-inspector {
    --ol-ink: #20344d;
    --ol-muted: #50647d;
    --ol-paper: #fff;
    --ol-line: #bfccdc;
    --ol-subtle: #f1f5f9;
    --ol-accent: #1565c0;
    --ol-on-accent: #fff;
    --ol-binding: #244e83;
    --ol-on-binding: #fff;
    --ol-focus: #3478bd;
    --ol-field-height: 30px;
    --ol-leading: 18px;
    --ol-font: 13px;
    --ol-small: 12px;
    --ol-heading: 14px;
    --ol-gap: 4px;
    --ol-inset: 8px;
    --ol-radius: 4px;
}
"""

CONTROLS = """
.ol-inspector {
    color: var(--ol-ink);
    background: var(--ol-paper);
    gap: var(--ol-gap);
    --q-primary: var(--ol-accent);
}
.ol-inspector .ol-heading {
    font-size: var(--ol-heading);
    font-weight: 500;
    color: var(--ol-ink);
}
.ol-inspector .ol-section {
    width: 100%;
    border-top: 1px solid var(--ol-line);
    padding-top: var(--ol-gap);
}
.ol-inspector .ol-note { font-size: var(--ol-small); color: var(--ol-muted); }
.ol-inspector > .q-field { width: 100%; }
.ol-inspector .ol-field-card .q-field__control { background: var(--ol-paper); }
.ol-inspector .q-field, .ol-inspector .q-checkbox { font-size: var(--ol-font); }
.ol-inspector .q-field__control {
    padding: 0 var(--ol-inset);
    min-height: var(--ol-field-height);
    height: auto;
    border-radius: var(--ol-radius);
}
.ol-inspector .q-field__input { min-height: var(--ol-leading); line-height: var(--ol-leading); }
.ol-inspector .q-field__prefix { margin-inline-end: var(--ol-gap); }
.ol-inspector .q-field__control-container { padding-block: 0; }
.ol-inspector .q-field__marginal { height: var(--ol-field-height); font-size: var(--ol-leading); }
.ol-inspector .q-field__native,
.ol-inspector .q-field__prefix,
.ol-inspector .q-field__suffix {
    min-height: var(--ol-field-height);
    padding-block: calc((var(--ol-field-height) - var(--ol-leading)) / 2);
    line-height: var(--ol-leading);
}
.ol-inspector .q-field__prefix, .ol-inspector .q-field__suffix {
    font-size: var(--ol-small);
    color: var(--ol-muted);
}
.ol-inspector .q-field__control:before { border-color: var(--ol-line); }
.ol-inspector .q-field--focused .q-field__control { color: var(--ol-focus); }
/* Keep longer labels above the input so they do not take space from the value. */
.ol-inspector .q-field--labeled { margin-top: var(--ol-leading); }
.ol-inspector .q-field--labeled .q-field__label {
    top: calc(-1 * var(--ol-leading));
    left: calc(-1 * var(--ol-inset));
    transform: none;
    line-height: var(--ol-leading);
    font-size: var(--ol-small);
    color: var(--ol-muted);
}
.ol-inspector .bound-field .q-field__control { background: var(--ol-binding); }
.ol-inspector .bound-field .q-field__native,
.ol-inspector .bound-field .q-field__marginal { color: var(--ol-on-binding); font-weight: 600; }
.ol-inspector .bound-field.q-field--focused .q-field__control {
    outline: 2px solid var(--ol-focus);
    outline-offset: 1px;
}
.ol-inspector .q-btn-toggle { background: var(--ol-subtle); }
.ol-inspector .q-btn-toggle .q-btn { font-size: var(--ol-small); }
.ol-inspector .q-btn-toggle .q-btn[aria-pressed=true] {
    background: var(--ol-accent);
    color: var(--ol-on-accent);
}
.ol-inspector .ol-run-style { color: var(--ol-muted); }
.ol-inspector .ol-run-style[aria-pressed=true] { color: var(--ol-accent); }
.ol-inspector .ol-field-card {
    padding: var(--ol-inset);
    gap: var(--ol-gap);
    background: var(--ol-subtle);
    border-radius: var(--ol-radius);
}
"""


def section(title: str) -> None:
    ui.label(title).classes("ol-heading ol-section")


def style_control(widget: ui.element) -> None:
    if isinstance(widget, ui.toggle):
        widget.props("dense no-caps spread unelevated").classes("w-full")
    elif isinstance(widget, (ui.input, ui.select, ui.number, ui.color_input)):
        widget.props("dense outlined")


def binding(variables: dict[str, str]) -> ui.select:
    widget = ui.select(variables).props("aria-label=Field").classes("bound-field")
    widget.tooltip("Linked field")
    with widget.add_slot("prepend"):
        ui.icon("data_object", size="18px")
    return widget


def color_control() -> ui.color_input:
    color = ui.color_input().props("prefix=Color aria-label=Color").classes("w-full")
    color.button.props("dense size=sm aria-label=Palette")
    return color
