"""Editor theme. The label content and print pipeline do not use these roles."""

from nicegui import ui

# Share role values across the editor. Scope the component rules to each surface.
COMPACT = """
:root {
    --ol-ink: #24312e;
    --ol-muted: #4d6559;
    --ol-paper: #fff;
    --ol-line: #bdcec1;
    --ol-subtle: #f3f6f3;
    --ol-wash: #e0efdf;
    --ol-accent: #306547;
    --ol-on-accent: #fff;
    --ol-binding: #285a46;
    --ol-on-binding: #fff;
    --ol-focus: #00735e;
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
}
.ol-form-card, .ol-form-row {
    width: 100%;
    padding: var(--ol-gap) var(--ol-inset);
    border: 1px solid var(--ol-line);
    border-radius: var(--ol-radius);
    overflow-wrap: anywhere;
}
.ol-form-card {
    background: var(--ol-subtle);
    gap: var(--ol-inset);
}
.ol-form-card > .q-field { width: 100%; }
.ol-form-card .q-field__control { background: var(--ol-paper); }
.ol-form-row { font-size: var(--ol-font); line-height: var(--ol-leading); }
.ol-form-row[aria-pressed=true] {
    border-color: var(--ol-accent);
    background: var(--ol-subtle);
    color: var(--ol-accent);
}
.ol-preview-pane {
    width: min(330px, 100%);
    height: 100%;
    flex: none;
    padding: 10px;
    border-left: 1px solid var(--ol-line);
    overflow-wrap: anywhere;
}
.ol-preview-body { flex: 1; min-height: 0; overflow-y: auto; gap: var(--ol-gap); }
.ol-input-row {
    flex: none;
    width: 100%;
    gap: var(--ol-gap);
    font-size: var(--ol-font);
    padding: var(--ol-inset);
    border: 1px solid transparent;
    border-radius: var(--ol-radius);
}
.ol-input-row.ol-current {
    border-color: var(--ol-accent);
    background: var(--ol-subtle);
}
.ol-input-row .q-field__control { background: var(--ol-paper); }
.ol-input-row .q-field--focused { outline: 2px solid var(--ol-focus); }
.ol-input-row [role=status]:empty { display:none; }
.ol-inspector button[aria-expanded=true] { background: var(--ol-subtle); }
@media (max-width: 1050px) {
    .ol-preview-pane {
        position: absolute;
        right: 0;
        top: 0;
        z-index: 2;
        box-shadow: -3px 0 12px #0002;
    }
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
.ol-inspector .ol-expression input { font-family: ui-monospace, monospace; }
.ol-inspector .ol-expression-error { color: var(--q-negative); }
.ol-inspector .ol-expression-error:empty, .ol-inspector .ol-note:empty { display: none; }
.ol-layer { min-height: 30px; padding-right: 4px; border-radius: 4px; cursor: default; }
.ol-layer:hover { background: rgba(0, 0, 0, 0.05); }
.ol-layer.ol-layer-selected { background: var(--ol-wash); }
.ol-layer:focus-visible { outline: 2px solid var(--q-primary); outline-offset: -2px; }
.ol-layer .ol-layer-button { color: var(--ol-muted); }
.ol-layer .ol-layer-button[aria-pressed="true"] { color: var(--q-primary); }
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
    --ol-header: #203e32;
    --ol-header-focus: #ffc36d;
    --ol-on-header: white;
    --ol-worktop: #e8ede8;
    --ol-rail: #f9fbf9;
    --ol-active: #235539;
    --ol-status: #344e40;
    --ol-tick: #81988a;
    --ol-selection: #00735e;
    --ol-top-height: 42px;
    --ol-tools-height: 39px;
    --ol-foot-height: 28px;
}
.ol-brand { width: 20px; height: 20px; filter: brightness(0) invert(1); }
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
    background: var(--ol-header);
    color: var(--ol-on-header);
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
    color: var(--ol-header);
    background: var(--ol-on-header);
    font-weight: 650;
    padding: 0 13px;
}
.ol-tools .q-btn, .ol-foot .q-btn { flex: none; }
.ol-tools .q-btn__content, .ol-foot .q-btn__content { flex-wrap: nowrap; }
/* The version gives way first in a narrow window (#292); its tooltip has it all. */
.ol-version { flex: 0 1 auto; min-width: 0; overflow: hidden; white-space: nowrap;
    text-overflow: ellipsis; }
.ol-tools {
    height: var(--ol-tools-height);
    border-bottom: 1px solid var(--ol-line);
    padding: 0 10px;
    gap: 3px;
    overflow-x: auto;
}
.ol-area {
    position: relative;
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
    scrollbar-width: thin;
}
.ol-rail .q-btn {
    max-width: 100%; width: 46px; height: 50px; font-size: 11px; padding: 0; flex: none;
}
.ol-rail .q-btn .q-icon { font-size: 20px; }
@media (max-height: 585px) {
    .ol-rail { gap: 2px; padding-top: 3px; }
    .ol-rail .q-btn { height: 38px; }
}
.ol-rail .q-separator { width: 32px; align-self: center; }
:is(.ol-tools,.ol-rail,.ol-foot) .q-btn:is([aria-pressed=true],[aria-expanded=true]) {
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
/* Keep the full set of controls in Properties at narrow widths. */
@media (max-width: 820px) {
    .ol-quick > :is(.ol-level,.ol-geometry:last-child) { display: none; }
    .ol-tools { padding-inline: 5px; }
    .ol-quick { gap: 4px; }
    .ol-foot .ol-selection { display: none; }
}
@media (max-width: 735px) {
    .ol-quick > .ol-align { display: none; }
    .ol-tools .q-btn { padding-inline: 4px; }
}
@media (max-width: 700px) {
    .ol-quick > :is(.ol-module,.ol-geometry) { display: none; }
}
@media (max-width: 760px) {
    .ol-foot:has(.ol-warning) .ol-dimensions { display: none; }
}
@media (max-width: 620px) {
    .ol-foot .ol-dimensions { display: none; }
}
@media (max-width: 600px) {
    .ol-quick > :not(:first-child) { display: none; }
}
"""


DIALOGS = """
.q-card.ol-dialog {
    background: var(--ol-paper);
    color: var(--ol-ink);
    font-size: var(--ol-font);
    max-width: calc(100vw - 48px) !important;
    max-height: calc(100dvh - 48px) !important;
    display: flex;
    flex-flow: column nowrap;
    gap: 0;
    padding: 0;
    overflow: hidden;
}
.ol-dialog .ol-title, .ol-dialog .ol-actions {
    width: 100%;
    flex: none;
    align-items: center;
    padding: 10px 16px;
    gap: var(--ol-inset);
}
.ol-dialog .ol-title {
    background: var(--ol-ink);
    color: var(--ol-paper);
    font-size: var(--ol-heading);
    font-weight: 500;
    padding-block: 6px;
    min-height: 44px;
}
.ol-dialog .ol-actions {
    border-top: 1px solid var(--ol-line);
    background: var(--ol-subtle);
}
.ol-dialog .ol-body {
    width: 100%;
    min-height: 0;
    overflow: auto;
    padding: 16px;
    gap: 12px;
    overflow-wrap: anywhere;
}
.ol-dialog .q-btn {
    text-transform: none;
    font-size: var(--ol-font);
    min-height: var(--ol-field-height);
}
.ol-dialog .q-field { min-width: 0; font-size: var(--ol-font); }
.ol-dialog :focus-visible { outline: 2px solid var(--ol-focus); outline-offset: 2px; }
.ol-dialog .q-btn-toggle {
    background: var(--ol-subtle);
    border: 1px solid var(--ol-line);
    box-shadow: none;
}
.ol-dialog .q-btn-toggle .q-btn { padding: 4px 12px; }
.ol-job-grid {
    display: grid;
    gap: 16px;
    width: 100%;
    grid-template-columns: minmax(0,1fr) minmax(0,1fr);
}
.ol-job-grid > * { min-width: 0; gap: 10px; }
.ol-job-grid.ol-with-form {
    grid-template-columns: minmax(240px,1fr) minmax(250px,1fr) minmax(280px,1.15fr);
}
.ol-job-grid .ol-live-form { grid-row: 1 / 3; }
.ol-job-grid .ol-job-controls { grid-column: -2; grid-row: 1; }
.ol-job-grid .ol-job-controls[inert] { opacity: .72; }
.ol-job-grid .ol-input-row { padding: 4px; }
.ol-job-grid .ol-input-row:focus-within { background: var(--ol-subtle); }
.ol-job-errors { max-height: 96px; overflow-y: auto; flex-wrap: nowrap; }
.ol-job-errors > * { flex: none; }
.ol-record-grid {
    display: grid;
    width: 100%;
    gap: 12px;
    grid-template-columns: minmax(0, 2fr) minmax(215px, 1fr);
}
.ol-record-grid > * { min-width: 0; }
.ol-job-proof { gap: 6px; }
.ol-record-grid .ol-proof { min-height: 96px; }
@media(max-width: 800px) {
    .ol-record-grid { grid-template-columns: minmax(0,1fr); }
}
.ol-records .q-table td, .ol-records .q-table tr { height: 23px; font-size: var(--ol-small); }
.ol-records .q-table td { padding: 1px 6px; }
.ol-records .q-checkbox { font-size: 24px; }
.ol-records .ol-exception { color: #85380b; background: #fff0ce; font-weight: 600; }
.ol-records .q-table__middle { max-height: 43vh; }
.ol-records thead { position: sticky; top: 0; background: var(--ol-subtle); z-index: 1; }
@media(max-width: 1050px) {
    .ol-job-grid.ol-with-form { grid-template-columns: minmax(220px,1fr) minmax(260px,1.1fr); }
}
@media(max-width: 620px) {
    .ol-job-grid, .ol-job-grid.ol-with-form { grid-template-columns: minmax(0,1fr); }
    .ol-job-grid .ol-job-controls { grid-row: auto; }
}
.ol-dialog .ol-split {
    width: 100%;
    display: grid;
    gap: 16px;
    grid-template-columns: repeat(2,minmax(0,1fr));
}
.ol-dialog .ol-split > * { min-width: 0; gap: 10px; }
.ol-dialog .ol-proof {
    display: flex;
    justify-content: center;
    align-items: center;
    background: var(--ol-subtle);
    border: 1px solid var(--ol-line);
    border-radius: var(--ol-radius);
    padding: 16px;
    width: 100%;
    min-height: 150px;
    flex: 1;
}
.ol-dialog .ol-proof img { max-width: 100%; max-height: 38vh; object-fit: contain; }
.ol-dialog .ol-preview { grid-template-columns: minmax(0,1fr) 180px; }
@media (max-width: 700px) {
    .ol-dialog .ol-split { grid-template-columns: minmax(0,1fr); }
}
.ol-results .q-table__middle { max-height: 42vh; overflow: auto; }
.ol-results thead th { position: sticky; top: 0; background: var(--ol-subtle); z-index: 1; }
.ol-stock { max-height: 38vh; overflow: auto; }
.ol-stock .q-radio { width: 100%; padding: 7px; }
.ol-stock .q-radio[aria-checked=true] { background: var(--ol-subtle); color: var(--ol-accent); }
"""
