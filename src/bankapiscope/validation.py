"""Small, dependency-free validators shared by mock bank and client."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


def normalise_iban(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", "", value).upper()


def iban_is_valid(value: object) -> bool:
    """ISO 13616 mod-97 check. Structure + checksum, not a registry lookup."""
    iban = normalise_iban(value)
    if not _IBAN_RE.match(iban) or not (15 <= len(iban) <= 34):
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(
        str(int(ch, 36)) if ch.isalpha() else ch for ch in rearranged
    )
    return int(digits) % 97 == 1


def parse_amount(value: object) -> Decimal | None:
    """Parse a Berlin-Group amount string into Decimal; None if invalid.

    Amounts travel as strings ({"currency": "EUR", "amount": "10.00"})
    precisely so nobody has to trust a float with money.
    """
    if isinstance(value, (int, float)) or not isinstance(value, str):
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if amount.is_nan() or amount.is_infinite():
        return None
    # At most two decimal places for EUR-style currencies in this mock.
    if -amount.as_tuple().exponent > 2:
        return None
    return amount
