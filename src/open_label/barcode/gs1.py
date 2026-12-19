"""GS1 data: application identifiers (AIs) and their values (ADR-0029).

OpenLabel converts friendly input (ISO dates, decimal weights, short GTINs, SSCC and GLN
without the check digit) to the GS1 form. zint checks the complete data last: lengths,
characters, dates and check digits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from open_label.barcode.encode import BarcodeError


@dataclass(frozen=True)
class Ai:
    name: str
    kind: str = "text"  # text, gtin, sscc, gln, date or decimal


NAMED: dict[str, Ai] = {
    "00": Ai("SSCC", "sscc"),
    "01": Ai("GTIN", "gtin"),
    "02": Ai("GTIN of contained items", "gtin"),
    "10": Ai("Batch or lot"),
    "11": Ai("Production date", "date"),
    "12": Ai("Due date", "date"),
    "13": Ai("Packaging date", "date"),
    "15": Ai("Best before date", "date"),
    "16": Ai("Sell by date", "date"),
    "17": Ai("Expiry date", "date"),
    "20": Ai("Variant"),
    "21": Ai("Serial number"),
    "22": Ai("Consumer product variant"),
    "240": Ai("Additional product ID"),
    "241": Ai("Customer part number"),
    "30": Ai("Variable count"),
    "37": Ai("Count of trade items"),
    "400": Ai("Customer order number"),
    "401": Ai("Consignment number"),
    "410": Ai("Ship to GLN", "gln"),
    "411": Ai("Bill to GLN", "gln"),
    "412": Ai("Purchased from GLN", "gln"),
    "413": Ai("Ship for GLN", "gln"),
    "414": Ai("Location GLN", "gln"),
    "415": Ai("Invoicing party GLN", "gln"),
    "420": Ai("Ship-to postal code"),
    "422": Ai("Country of origin"),
    "7003": Ai("Expiry date and time"),
}
for _n in range(6):  # the last digit is the number of decimals
    NAMED[f"310{_n}"] = Ai(f"Net weight, kg ({_n} decimals)", "decimal")
    NAMED[f"320{_n}"] = Ai(f"Net weight, lb ({_n} decimals)", "decimal")
    NAMED[f"330{_n}"] = Ai(f"Gross weight, kg ({_n} decimals)", "decimal")


def name(ai: str) -> str:
    """The name of an AI for messages, such as "Expiry date (17)"."""
    known = NAMED.get(ai)
    return f"{known.name} ({ai})" if known else f"AI ({ai})"


def check_digit(digits: str) -> str:
    """The GS1 mod-10 check digit of a number without it."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return str(-total % 10)


def prepare(ai: str, value: str) -> str:
    """The GS1 form of a value. Values that do not fit stay as they are: zint reports them."""
    value = value.strip()
    if not value:
        raise BarcodeError(f"{name(ai)}: the value is empty.")
    kind = NAMED[ai].kind if ai in NAMED else "text"
    if kind == "gtin" and value.isdigit() and len(value) in (8, 12, 13):
        return value.zfill(14)  # GTIN-8, -12 and -13 with their check digit
    if kind == "sscc" and value.isdigit() and len(value) == 17:
        return value + check_digit(value)
    if kind == "gln" and value.isdigit() and len(value) == 12:
        return value + check_digit(value)
    if kind == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value[2:4] + value[5:7] + value[8:10]
    if kind == "decimal" and re.fullmatch(r"\d+([.,]\d+)?", value) and not value.isdigit():
        decimals = int(ai[3])
        try:
            number = Decimal(value.replace(",", "."))
        except InvalidOperation:
            return value
        scaled = (number * 10**decimals).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return str(scaled).zfill(6)
    return value


def zint_data(items: list[tuple[str, str]]) -> str:
    """The data in zint's bracket syntax: `[01]09501101530003[17]270131`."""
    if not items:
        raise BarcodeError("The GS1 barcode has no application identifier.")
    return "".join(f"[{ai}]{prepare(ai, value)}" for ai, value in items)


def zint_message(message: str) -> str:
    """zint's message with the AI names: "Error 261: AI (17) position 3: Invalid month"
    becomes "Expiry date (17) position 3: Invalid month"."""
    message = re.sub(r"^Error \d+: ", "", message)
    return re.sub(r"AI \((\d{2,4})\)", lambda m: name(m.group(1)), message)
