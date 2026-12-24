"""The print form (ADR-0041, ADR-0045, #251): the prompted fields in form order, the
checks of what the operator types, defaults and remembered values, pending lookups, and
the steps of a job with per-label inputs.

The model gives the rules: what is valid, which value wins, whether a lookup answer is
stale. The views own focus and Enter. Nothing here imports NiceGUI.
"""

from __future__ import annotations

import functools
import json
import os
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import regex

from freepine.data.computed import Expressions
from freepine.data.dataset import Value
from freepine.document.model import LabelDocument, Prompt
from freepine.printing.planner import Check, Job, Reason, RecordPlan, Result
from freepine.printing.selection import RecordId
from freepine.render.scene import Scene

Level = Literal["job", "label"]
MAX_KEYS = 1000  # remembered values of one `remember_by` field (ADR-0049)


@dataclass(frozen=True)
class FormField:
    """A prompted field in form order, with its caption resolved."""

    id: str
    name: str
    caption: str  # the prompt's caption, or the field name
    help: str
    group: str
    prompt: Prompt
    # The default without data: literals and expressions of literals. The print dialog
    # calculates it again with the record's values (#346).
    default: str = ""
    key_name: str = ""  # the name of the `remember_by` field


@dataclass(frozen=True)
class Form:
    """The inputs of a label: once per job, then for each label. Inside each section,
    fields with the same group stay together, in the order of the group's first field;
    otherwise `print.form` order holds. The Data panel preview, the keyboard order and
    the live form all use this order."""

    job_fields: tuple[FormField, ...]
    label_fields: tuple[FormField, ...]
    # Fields that are not prompted but change with the inputs (a lookup or an
    # expression), shown read-only below them. Empty until #238 and #252.
    shown_fields: tuple[str, ...] = ()

    def empty(self) -> bool:
        """No prompts: the views leave the form out."""
        return not self.job_fields and not self.label_fields

    @property
    def fields(self) -> tuple[FormField, ...]:
        return self.job_fields + self.label_fields

    def field(self, field_id: str) -> FormField:
        return next(f for f in self.fields if f.id == field_id)

    def level(self, field_id: str) -> Level:
        return "label" if self.field(field_id).prompt.per_label else "job"


def _grouped(fields: list[FormField]) -> tuple[FormField, ...]:
    order: dict[str, list[FormField]] = {}
    for item in fields:  # an empty group is its own place for each field
        key = item.group if item.group else f"\x00{item.id}"
        order.setdefault(key, []).append(item)
    return tuple(item for group in order.values() for item in group)


def form(document: LabelDocument) -> Form:
    """The form of a label, from `LabelDocument.prompted()`."""
    expressions = Expressions(document)
    names = {v.id: v.name for v in document.variables}
    fields = [
        FormField(
            v.id,
            v.name,
            v.prompt.caption or v.name,
            v.prompt.help,
            v.prompt.group,
            v.prompt,
            expressions.default_text(v, {}.get),
            names.get(v.prompt.remember_by, ""),
        )
        for v in document.prompted()
        if v.prompt is not None
    ]
    return Form(
        _grouped([f for f in fields if not f.prompt.per_label]),
        _grouped([f for f in fields if f.prompt.per_label]),
    )


# ---------------------------------------------------------------- checks


@dataclass(frozen=True)
class InputCheck:
    """The check of one input. `malformed` and a required `empty` block Print; `no-match`
    is missing data: it needs Print anyway (ADR-0041)."""

    state: Literal["valid", "empty", "malformed", "no-match"]
    message: str = ""

    @property
    def blocks(self) -> bool:
        return self.state in ("empty", "malformed")


VALID = InputCheck("valid")
MAX_INPUT = 1000  # a pattern never runs on more than this (ADR-0041)
PATTERN_LIMIT = 0.5  # seconds: a pattern from a label could run for hours (#422)


def _number(text: str) -> Decimal | None:
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


@functools.lru_cache(maxsize=256)  # the form checks each value more than once
def _matches(pattern: str, text: str) -> bool | None:
    """Whether the whole text matches the pattern, or None when that takes too long. The
    model already checked the pattern with `re`, which cannot be stopped."""
    try:
        return regex.fullmatch(pattern, text, timeout=PATTERN_LIMIT) is not None
    except TimeoutError:
        return None


def check_value(prompt: Prompt, text: str) -> InputCheck:
    """Check what the operator typed, also in an optional input that is not empty."""
    if not text.strip():
        if not prompt.required:
            return VALID
        return InputCheck(
            "empty", "Choose a value." if prompt.input == "choice" else "Enter a value."
        )
    kind = prompt.input
    if kind == "text":
        if len(text) > min(prompt.length_limit, MAX_INPUT):
            return InputCheck("malformed", f"Use at most {prompt.length_limit} characters.")
        if prompt.pattern is not None:
            matches = _matches(prompt.pattern, text)
            if matches is None:
                return InputCheck("malformed", "The pattern of this field takes too long.")
            if not matches:
                return InputCheck("malformed", "The value does not have the expected form.")
        return VALID
    if kind == "number":
        number = _number(text.strip())
        if number is None:
            hint = " Use a point for decimals." if "," in text else ""
            return InputCheck("malformed", f"Enter a number.{hint}")
        exponent = number.normalize().as_tuple().exponent
        places = max(0, -exponent) if isinstance(exponent, int) else 0
        if prompt.decimals is not None and places > prompt.decimals:
            if prompt.decimals == 0:
                return InputCheck("malformed", "Enter a whole number.")
            return InputCheck("malformed", f"Use at most {prompt.decimals} decimal places.")
        return _in_range(prompt, number, Decimal)
    if kind == "date":
        try:
            day = date.fromisoformat(text.strip())
        except ValueError:
            return InputCheck("malformed", "Enter a date like 2026-12-20.")
        return _in_range(prompt, day, date.fromisoformat)
    if kind == "choice":
        if text not in {c.value for c in prompt.choices}:
            return InputCheck("malformed", "Choose one of the values.")
        return VALID
    if text not in (prompt.checked_value, prompt.unchecked_value):
        return InputCheck("malformed", "Check or clear the box.")
    return VALID


def _in_range(prompt: Prompt, value, parse: Callable) -> InputCheck:
    low = parse(prompt.min) if prompt.min is not None else None
    high = parse(prompt.max) if prompt.max is not None else None
    if (low is not None and value < low) or (high is not None and value > high):
        if low is not None and high is not None:
            return InputCheck("malformed", f"Enter a value from {prompt.min} to {prompt.max}.")
        if low is not None:
            return InputCheck("malformed", f"Enter {prompt.min} or more.")
        return InputCheck("malformed", f"Enter {prompt.max} or less.")
    return VALID


# ---------------------------------------------------------------- state


@dataclass
class FormState:
    """What the operator has entered, in one job. A typed value wins over a remembered
    value, which wins over the default (ADR-0041)."""

    form: Form
    defaults: dict[str, str] = field(default_factory=dict)
    remembered: dict[str, str] = field(default_factory=dict)
    # For `remember_by` fields (ADR-0049): every kept value by its key, and the key now.
    # `remembered` has the value for that key.
    keyed: dict[str, dict[str, str]] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    # Remembered values that the operator accepted for a held label, when it is open again:
    # (value, key, note). A newer remembered value does not replace them.
    confirmed: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    revision: int = 0  # goes up at each set(); lookup answers carry the one they ran for
    typed: dict[str, str] = field(default_factory=dict)
    _pending: dict[str, int] = field(default_factory=dict)
    _no_match: set[str] = field(default_factory=set)

    @classmethod
    def start(
        cls,
        form: Form,
        remembered: Mapping[str, str] | None = None,
        keyed: Mapping[str, Mapping[str, str]] | None = None,
    ) -> FormState:
        """A new form: defaults from the prompts, remembered values for `remember` fields."""
        defaults = {f.id: f.default for f in form.fields}
        kept = {
            f.id: (remembered or {})[f.id]
            for f in form.fields
            if f.prompt.remember and not f.prompt.remember_by and f.id in (remembered or {})
        }
        return cls(form, defaults, kept, {k: dict(v) for k, v in (keyed or {}).items()})

    def value(self, field_id: str) -> str:
        if field_id in self.typed:
            return self.typed[field_id]
        if field_id in self.confirmed:
            return self.confirmed[field_id][0]
        if field_id in self.remembered:
            return self.remembered[field_id]
        return self.defaults.get(field_id, "")

    def set(self, field_id: str, text: str) -> int:
        """The operator typed. Defaults no longer replace this value. A lookup that runs
        for the old value is cancelled. Returns the new revision."""
        self.form.field(field_id)
        self.revision += 1
        self.typed[field_id] = text
        self._pending.pop(field_id, None)
        self._no_match.discard(field_id)
        return self.revision

    def set_default(self, field_id: str, text: str) -> None:
        """A default that was calculated again, for example after a lookup. A typed value
        keeps winning."""
        self.defaults[field_id] = text

    def from_default(self, field_id: str) -> bool:
        """Nobody typed a value, and none is remembered: the default shows."""
        return not any(field_id in v for v in (self.typed, self.confirmed, self.remembered))

    def update_defaults(self, values: Mapping[str, Value], level: Level | None = None) -> list[str]:
        """Take the defaults that the data calculated (#346): `values` are the record's
        values with `values()` laid over them, after lookups. `level` limits it to the
        inputs of one level. Returns the fields whose shown value changed."""
        changed = []
        for item in self.form.fields if level is None else self.fields(level):
            value = values.get(item.id)
            if value is None or not value.defaulted or value.text == self.defaults.get(item.id):
                continue
            self.set_default(item.id, value.text)
            if self.from_default(item.id):
                changed.append(item.id)
        return changed

    def update_remembered(
        self, values: Mapping[str, Value], level: Level | None = None
    ) -> list[str]:
        """Take the remembered values for the keys in the record's `values` (ADR-0049).
        Returns the fields whose shown value changed."""
        changed = []
        for item in self.form.fields if level is None else self.fields(level):
            if not item.prompt.remember_by:
                continue
            before = self.value(item.id)
            key = self.keys[item.id] = _key_text(values.get(item.prompt.remember_by))
            if item.id in self.confirmed and self.confirmed[item.id][1] != key:
                del self.confirmed[item.id]
            kept = self.keyed.get(item.id, {}).get(key) if key else None
            if kept is None:
                self.remembered.pop(item.id, None)
            else:
                self.remembered[item.id] = kept
            if self.value(item.id) != before:
                changed.append(item.id)
        return changed

    def keep_sent(self, sent: FormState) -> None:
        """The per-label values of the label that was sent, for the next labels."""
        for item in self.form.label_fields:
            if item.prompt.remember_by:
                if key := sent.keys.get(item.id):
                    self.keyed.setdefault(item.id, {})[key] = sent.value(item.id)
            elif item.prompt.remember:
                self.remembered[item.id] = sent.value(item.id)

    def remembered_note(self, field_id: str) -> str:
        """Tells the operator that the input shows a remembered value (ADR-0049)."""
        if field_id in self.typed:
            return ""
        if field_id in self.confirmed:
            return self.confirmed[field_id][2]
        if not self.remembered.get(field_id):
            return ""
        key = self.keys.get(field_id)
        what = f"Remembered for {self.form.field(field_id).key_name} {key}" if key else ""
        return f"{what or 'Last value entered'}. Check it."

    def check(self, field_id: str) -> InputCheck:
        result = check_value(self.form.field(field_id).prompt, self.value(field_id))
        if result.state == "valid" and field_id in self._no_match:
            return InputCheck("no-match", "No match.")
        return result

    def fields(self, level: Level) -> tuple[FormField, ...]:
        return self.form.job_fields if level == "job" else self.form.label_fields

    def blocking(self, level: Level) -> list[str]:
        """The inputs of a level that block Print, in form order."""
        return [f.id for f in self.fields(level) if self.check(f.id).blocks]

    def complete(self, level: Level) -> bool:
        """Every input of the level has a valid value, and no lookup is still running.
        The only test that print when complete needs; preflight still runs after it."""
        fields = self.fields(level)
        return not self.blocking(level) and not any(f.id in self._pending for f in fields)

    def values(self, level: Level | None = None) -> dict[str, Value]:
        """The entered values, as the planner overlays them on the record's values."""
        fields = self.form.fields if level is None else self.fields(level)
        return {f.id: Value(self.value(f.id), defaulted=self.from_default(f.id)) for f in fields}

    # Lookups run off the UI thread (#252). The view starts one when a key input loses
    # focus or gets Enter, and waits while it is pending.

    def start_lookup(self, field_id: str) -> int:
        """A lookup starts for the current value: returns the revision it is for."""
        self._pending[field_id] = self.revision
        return self.revision

    def pending(self, field_id: str) -> int | None:
        """The revision whose lookup is still running for this input, or None."""
        return self._pending.get(field_id)

    def cancel_lookup(self, field_id: str) -> None:
        """An edit, Stop or an error: the answer will be ignored."""
        self._pending.pop(field_id, None)

    def apply_lookup(
        self,
        field_id: str,
        revision: int,
        matched: bool,
        defaults: Mapping[str, str] | None = None,
    ) -> bool:
        """The answer of a lookup. False when it is stale: the input changed, or the
        lookup was cancelled. Otherwise it records a match or "no match" for the key and
        sets the defaults that the lookup fills."""
        if self._pending.get(field_id) != revision:
            return False
        del self._pending[field_id]
        if matched:
            self._no_match.discard(field_id)
        else:
            self._no_match.add(field_id)
        for target, text in (defaults or {}).items():
            self.set_default(target, text)
        return True

    def next_label(self) -> None:
        """Start the inputs of the next label: per-label values typed for the last one are
        cleared. A remembered value is filled in again, for the operator to confirm."""
        for item in self.form.label_fields:
            self.typed.pop(item.id, None)
            self.confirmed.pop(item.id, None)
            self._pending.pop(item.id, None)
            self._no_match.discard(item.id)
        self.revision += 1

    def label_copy(self) -> FormState:
        """The inputs now, to keep for one label. Without the values of other keys."""
        return FormState(
            self.form,
            dict(self.defaults),
            dict(self.remembered),
            keys=dict(self.keys),
            confirmed=dict(self.confirmed),
            typed=dict(self.typed),
            _no_match=set(self._no_match),
        )

    def open_label(self, kept: FormState | None, accepted: bool) -> None:
        """Show the per-label inputs of `kept` again, or of a new label. `accepted`: the
        operator had completed them, so their remembered values stay as they were."""
        self.next_label()
        for item in self.form.label_fields if kept is not None else ():
            if item.id in kept.typed:
                self.typed[item.id] = kept.typed[item.id]
            elif item.id in kept.confirmed:
                self.confirmed[item.id] = kept.confirmed[item.id]
            elif accepted and item.id in kept.remembered:
                note = kept.remembered_note(item.id)
                value = kept.remembered[item.id]
                self.confirmed[item.id] = (value, kept.keys.get(item.id, ""), note)
            if item.id in kept._no_match:
                self._no_match.add(item.id)


def _key_text(value: Value | None) -> str:
    """A `remember_by` field's value as a key. Empty when the record has no such value."""
    if value is None or value.provisional or value.problem or value.no_match or value.failed:
        return ""
    return value.text.strip()


class Remembered:
    """Values of `remember` fields on this computer, by document ID and field ID
    (ADR-0041). A field with `remember_by` has one value for each key (ADR-0049): the key
    field's ID in `by`, and `values`, the key used last at the end. Not in the label file.
    A file that cannot be read is treated as empty."""

    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path)

    def _all(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def load(self, document_id: str) -> dict[str, str]:
        values = self._all().get(document_id, {})
        if not isinstance(values, dict):
            return {}
        return {k: v for k, v in values.items() if isinstance(v, str)}

    def load_keyed(self, document_id: str, form: Form) -> dict[str, dict[str, str]]:
        """The values by key of the `remember_by` fields. Values that were kept for
        another key field are not used."""
        stored = self._all().get(document_id)
        found = {}
        for item in form.fields:
            entry = stored.get(item.id) if isinstance(stored, dict) else None
            if not item.prompt.remember_by or not isinstance(entry, dict):
                continue
            values = entry.get("values")
            if entry.get("by") == item.prompt.remember_by and isinstance(values, dict):
                found[item.id] = {k: v for k, v in values.items() if isinstance(v, str)}
        return found

    def save(self, document_id: str, form: Form, *states: FormState) -> None:
        """Keep the values of the `remember` fields after a job was sent. One state for
        each label with its own inputs, in the order of the job."""
        kept: dict[str, Any] = {}
        # From the file: another window may have kept other keys meanwhile.
        keyed = self.load_keyed(document_id, form)
        for item in form.fields:
            if not item.prompt.remember:
                continue
            if not item.prompt.remember_by:
                kept[item.id] = states[-1].value(item.id)
                continue
            values = keyed.get(item.id, {})
            sent = [(state.keys[item.id], state) for state in states if state.keys.get(item.id)]
            for key, state in sent:
                values.pop(key, None)  # the key used last goes to the end
                values[key] = state.value(item.id)
            if sent:
                values = dict(list(values.items())[-MAX_KEYS:])
                kept[item.id] = {"by": item.prompt.remember_by, "values": values}
        if not kept:
            return
        data = self._all()
        stored = data.get(document_id)
        data[document_id] = {**(stored if isinstance(stored, dict) else {}), **kept}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)


# ---------------------------------------------------------------- per-label steps


@dataclass(frozen=True)
class LabelStep:
    """One entry of the per-label inputs: a label with its identical copies (ADR-0048)."""

    index: int  # from 0 among the job's steps: "Label 3 of 10" is index 2
    total: int
    record: RecordId
    copy: int  # 1 to `quantity`
    position: int  # the record's place among the printed records: its counter numbers
    quantity: int = 1  # the steps of this record, from a quantity field
    copies: int = 1  # identical labels that this step prints, from Copies


@dataclass(frozen=True)
class LabelProof:
    """What the next label will be, before it is sent: its values, scene, check and
    reasons. `send` takes exactly this proof."""

    step: LabelStep
    values: Mapping[str, str]
    revision: int
    scene: Scene | None
    check: Check
    reasons: tuple[Reason, ...]


class StaleProof(ValueError):
    """The proof no longer matches the step or the inputs: prepare it again."""


@dataclass(frozen=True)
class HeldLabel:
    """What the operator entered for one step of a job that prints together (ADR-0049).
    `values` are all its resolved values, without counters and print times: they print even
    if the data changes. None: the entry is not complete."""

    state: FormState
    values: Mapping[str, Value] | None


class LabelSteps:
    """A job that prints one label at a time, with per-label inputs (ADR-0041). Labels
    that are not sent make no reservation. Each label of a quantity field has its own
    inputs. Copies are identical: one step prints them all (ADR-0048).

    With `together`, `hold` keeps each label and nothing is sent. After the last one there
    is no current step: the job is ready for the review (ADR-0049)."""

    def __init__(self, job: Job, state: FormState, together: bool = False) -> None:
        self.job = job
        self.together = together
        self.kept: dict[int, HeldLabel] = {}  # by step index
        self._opened = state.revision  # the inputs of the current step were not changed since
        self.series_id = str(uuid.uuid4())
        self.state = state
        plans = {p.record: p for p in job.record_plans()}
        self.plans: Mapping[RecordId, RecordPlan] = plans
        separate = job.quantity_field() is not None and not job.counted
        entries = []
        for record, position, count in job.runs():
            quantity, copies = (count, 1) if separate else (1, count)
            entries += [(record, n + 1, position, quantity, copies) for n in range(quantity)]
        self.steps: Sequence[LabelStep] = [
            LabelStep(index, len(entries), *entry) for index, entry in enumerate(entries)
        ]
        self.index = 0
        self.stopped = False

    def current(self) -> LabelStep | None:
        if self.stopped or self.index >= len(self.steps):
            return None
        return self.steps[self.index]

    def prepare(
        self, scene_for: Callable[[LabelStep, Mapping[str, str]], Scene] | None = None
    ) -> LabelProof:
        """Check and preview the current label with the values entered now. No
        reservation, no advance. Raises StaleProof when there is no current label."""
        step = self.current()
        if step is None:
            raise StaleProof("The job has no more labels.")
        values = {f.id: self.state.value(f.id) for f in self.state.form.label_fields}
        reasons = list(self.plans[step.record].reasons)
        for item in self.state.form.label_fields:
            result = self.state.check(item.id)
            if result.state != "valid":
                code = "input-no-match" if result.state == "no-match" else "input"
                reasons.append(Reason(code, f'"{item.caption}": {result.message}', item.id))
        blocked = any(self.state.check(f.id).blocks for f in self.state.form.label_fields)
        check = Check.PROBLEM if blocked else Check.WARNING if reasons else Check.OK
        scene = scene_for(step, values) if scene_for is not None else None
        return LabelProof(step, values, self.state.revision, scene, check, tuple(reasons))

    def send(self, proof: LabelProof, sender: Callable[[LabelProof], object]) -> object:
        """Send the label of `proof` with `sender`, then move to the next label. Refuses a
        proof whose step or values changed since it was prepared, and a label whose
        inputs block Print. The reservation of the record's numbers on its first label
        comes with the state file (#236)."""
        self._sendable(proof)
        result = sender(proof)
        self.index += 1
        self.state.next_label()
        return result

    def _sendable(self, proof: LabelProof) -> LabelStep:
        step = self.current()
        if step is None or proof.step != step or proof.revision != self.state.revision:
            raise StaleProof("The label or its values changed. Check it again.")
        if proof.check is Check.PROBLEM:
            raise StaleProof("The label has inputs that are not valid.")
        return step

    def is_held(self, index: int) -> bool:
        return index in self.kept and self.kept[index].values is not None

    @property
    def held(self) -> int:
        """The number of complete labels."""
        return sum(self.is_held(i) for i in range(len(self.steps)))

    @property
    def reviewing(self) -> bool:
        """Every label is held, and none is open."""
        return (
            self.together
            and bool(self.steps)
            and not self.stopped
            and self.index >= len(self.steps)
        )

    @property
    def last(self) -> bool:
        """The review follows the current step."""
        return all(self.is_held(s.index) for s in self.steps if s.index != self.index)

    def labels(self) -> list[tuple[LabelStep, HeldLabel]]:
        """The labels of the job, in order. Only for the review: then all are held."""
        return [(step, self.kept[step.index]) for step in self.steps]

    def hold(self, proof: LabelProof, values: Mapping[str, Value]) -> None:
        """Keep the label of `proof` with its resolved `values`, then open the next label
        that is not complete, or the review. Refuses what `send` refuses."""
        step = self._sendable(proof)
        self.kept[step.index] = HeldLabel(self.state.label_copy(), dict(values))
        self.state.keep_sent(self.state)
        following = step.index + 1
        if self.last:
            following = len(self.steps)
        elif following == len(self.steps):
            following = next(s.index for s in self.steps if not self.is_held(s.index))
        self._open(following)

    def go(self, index: int) -> None:
        """Open another label. What was typed in the current one stays, but if it changed
        it must be completed again."""
        step = self.current()
        if step is not None and self.state.revision != self._opened:
            self.kept[step.index] = HeldLabel(self.state.label_copy(), None)
        self._open(index)

    def _open(self, index: int) -> None:
        self.index = index
        kept = self.kept.get(index)
        self.state.open_label(kept.state if kept else None, self.is_held(index))
        self._opened = self.state.revision

    def stop(self) -> None:
        self.stopped = True


def needs_steps(form: Form, job: Job) -> bool:
    """A job with per-label inputs prints one label at a time."""
    return bool(form.label_fields) and any(p.result is Result.PRINT for p in job.record_plans())
