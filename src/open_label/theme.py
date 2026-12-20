"""Editor theme. The label content and print pipeline do not use these roles."""

from nicegui import ui

# Share role values across the editor. Scope the component rules to each surface.
COMPACT = """
:root {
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


WORKSPACE = """
:root {
    --ol-navy: #223953;
    --ol-header-focus: #ffc36d;
    --ol-on-navy: white;
    --ol-worktop: #e8edf3;
    --ol-rail: #f9fbfd;
    --ol-wash: #e2edfb;
    --ol-active: #114a88;
    --ol-status: #344e69;
    --ol-tick: #91a5ba;
    --ol-selection: #2578cf;
    --ol-top-height: 42px;
    --ol-tools-height: 39px;
    --ol-foot-height: 28px;
}
.ol-header, .ol-area, .ol-foot, .ol-rail, .ol-top, .ol-tools {
    padding: 0;
    gap: 0;
    width: 100%;
    font: 13px/1.3 system-ui, sans-serif;
    color: var(--ol-ink);
    background: var(--ol-paper);
    white-space: nowrap;
}
.ol-top {
    height: var(--ol-top-height);
    background: var(--ol-navy);
    color: var(--ol-on-navy);
    padding: 0 12px;
    gap: 6px;
}
.ol-title { flex: 1; text-align: center; overflow: hidden; text-overflow: ellipsis; }
:is(.ol-top,.ol-tools,.ol-rail,.ol-foot) .q-btn {
    font: inherit;
    min-height: 0;
    height: 30px;
    padding: 0 7px;
    border-radius: var(--ol-radius);
}
:is(.ol-top,.ol-tools,.ol-rail,.ol-foot) .q-btn .q-icon { font-size: 18px; }
:is(.ol-top,.ol-tools,.ol-foot) .q-separator { height: 17px; align-self: center; margin: 0 5px; }
.ol-top .ol-print {
    color: var(--ol-navy);
    background: var(--ol-on-navy);
    font-weight: 650;
    padding: 0 13px;
}
.ol-tools {
    height: var(--ol-tools-height);
    border-bottom: 1px solid var(--ol-line);
    padding: 0 10px;
    gap: 3px;
    overflow-x: auto;
}
.ol-area {
    height: calc(100vh - var(--ol-top-height) - var(--ol-tools-height) - var(--ol-foot-height));
    background: var(--ol-worktop);
}
.ol-grid { background-image: radial-gradient(var(--ol-line) 1px, transparent 1px);
    background-size: 16px 16px; }
.ol-rail {
    align-items: center;
    width: 54px;
    height: 100%;
    flex: none;
    gap: 6px;
    padding-top: 7px;
    background: var(--ol-rail);
    border-right: 1px solid var(--ol-line);
    overflow-y: auto;
}
.ol-rail .q-btn { width: 46px; height: 50px; font-size: 11px; padding: 0; flex: none; }
.ol-rail .q-btn .q-icon { font-size: 20px; }
.ol-rail .q-separator { width: 32px; align-self: center; }
:is(.ol-tools,.ol-rail) .q-btn:is([aria-pressed=true],[aria-expanded=true]) {
    background: var(--ol-wash);
    color: var(--ol-active);
}
:is(.ol-header,.ol-rail,.ol-foot) button:focus-visible { outline: 2px solid var(--ol-focus); }
.ol-top button:focus-visible { outline-color: var(--ol-header-focus); }
.ol-foot {
    height: var(--ol-foot-height);
    background: var(--ol-rail);
    color: var(--ol-status);
    font-size: 12px;
    gap: 4px;
    padding: 0 10px;
    border-top: 1px solid var(--ol-line);
}
.ol-foot .q-btn { height: 24px; padding: 0 4px; }
.ol-foot .ol-selection { border-left: 1px solid var(--ol-line); padding-left: 10px; }
.ol-quick { gap: 7px; }
.ol-quick > .q-field.ol-family { width: 160px; }
.ol-quick > .q-field.ol-size { width: 82px; }
.ol-quick > .q-field.ol-align { width: 96px; }
.ol-quick > .q-field.ol-module { width: 165px; }
.ol-quick > .q-field.ol-level, .ol-quick > .q-field.ol-geometry { width: 124px; }
.ol-quick .q-checkbox__inner { color: var(--ol-ink); font-size: 30px; }
.ol-quick .q-checkbox[aria-checked=true] { background: var(--ol-wash); }
@media (max-width: 1050px) {
    .ol-foot { gap: 2px; padding: 0 5px; }
    .ol-foot:has(.ol-warning) .ol-selection { display: none; }
    .ol-quick > .q-field.ol-family { width: 130px; }
}

.ol-foot .q-btn { font-size: 12px; }
.ol-foot .q-btn .q-icon { font-size: 16px; }
.ol-foot { overflow-x: auto; }
.ol-drawer, .ol-drawer .q-drawer__content { gap: 0; padding: 0; }
.ol-drawer .q-tab-panel { padding: 10px; }
.ol-tabs { border-bottom: 1px solid var(--ol-line); padding: 0 5px; }
.ol-tabs .q-tab__label { font: 13px system-ui, sans-serif; }
.ol-tabs .q-tab--active { color: var(--ol-active); background: var(--ol-wash); }
.ol-tabs .q-tab--active .q-tab__label { font-weight: 650; }
.ol-tabs .q-btn .q-icon { font-size: 17px; }
.ol-quick .q-field:not(:hover) .q-field__control:before { border-color: transparent; }
.ol-quick .q-checkbox { padding: 4px; border-radius: var(--ol-radius); }
.ol-quick .q-checkbox .q-icon { font-size: 19px; }
.ol-quick .q-field__native { flex-wrap: nowrap; overflow: hidden; }
.ol-quick .q-field__native > span { text-overflow: ellipsis; overflow: hidden; }
.ol-quick .q-field__native > input { min-width: 0; }
.ol-quick .q-select .q-field__native > input { width: 1px; }
.ol-quick .q-select .q-field__native > input:focus { width: auto; }
"""
