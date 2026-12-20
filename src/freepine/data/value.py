"""The value of a field for one record."""

from __future__ import annotations

from dataclasses import dataclass, field

from freepine.expressions import Val


@dataclass(frozen=True)
class Value:
    """The value of a variable for one record.

    `provisional` is True when the value is the stored stand-in, not live data.
    `problem` says why, when there is a reason the user should know.
    """

    text: str
    provisional: bool = False
    problem: str | None = None
    no_match: bool = False  # a lookup found no row for the record's key (ADR-0037)
    failed: bool = False  # a computed field whose expression failed (ADR-0040)
    # A prompted field's default, not a typed or remembered value: it is calculated again
    # with the record's data, for example after a lookup (#346)
    defaulted: bool = field(default=False, compare=False)
    # The value in expressions when it is not `text` (ADR-0040): a counter's number, a
    # print date or time, a computed value, or a value before its format.
    typed: Val | None = field(default=None, compare=False)
