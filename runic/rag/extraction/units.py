"""Numbers with their units, as they stand in documents and tables.

A number is only right together with its unit.  :func:`read_number` reads both and
returns the number in the unit that an attribute has in the ontology.  It returns
None for everything that is not clear, so that a person can look at it.
"""

from __future__ import annotations

import math
import re
import unicodedata

__all__ = ["read_number"]

_MINUS = str.maketrans({"\N{MINUS SIGN}": "-", "\N{NON-BREAKING HYPHEN}": "-"})
_LEADING_DASH = re.compile(r"^\s*[\u2012\u2013](?=\d)")
# Groups of three digits after a space, a narrow space or an apostrophe.
_GROUPS = re.compile(
    r"(?<![\d.,])(\d{1,3})((?:[ \u00a0\u2009\u202f'\u2019]\d{3})+)(?!\d)"
)
# "x 10^-3", also with small digits above the line.
_POWER = re.compile(
    r"\s*[x\u00d7\u00b7*]\s*10"
    r"(?:\^\s*([-+]?\d+)|([\u207a\u207b]?[\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+))"
)
# A minus after a letter belongs to a name, e.g. GB-7.
_NUMBER = re.compile(r"(?:(?<!\w)-)?\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?")
_THOUSANDS = re.compile(r"-?\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*")
# What shows that the digits before it are only a part of a number.
_GOES_ON = re.compile(r"\s\d{3}|/\d")
# Further numbers before the unit, e.g. in "10-16 bar" and "16 +/- 2 bar".
_MORE = re.compile(
    r"(?:\s*(?:\+/-|\.{2,3}|to|bis|[-~\u2013\u2014\u2026\u00b1])\s*[-+]?\d[\d.,]*)+"
)
_UNIT_ENDS = re.compile(r"[\s()\[\],;:=~]|/(?=\d)")

# Each quantity has the size of its units.  Kelvin is apart from the other units
# of temperature, because it is often used for a difference.
_QUANTITIES: tuple[dict[str, float], ...] = (
    {
        "Pa": 1, "hPa": 1e2, "kPa": 1e3, "MPa": 1e6, "mbar": 1e2, "bar": 1e5,
        "barg": 1e5, "bara": 1e5, "psi": 6894.757293168, "atm": 101325,
    },
    {
        "mW": 1e-3, "W": 1, "kW": 1e3, "MW": 1e6, "GW": 1e9, "PS": 735.49875,
        "hp": 745.6998715823, "BTU/h": 0.29307107017,
    },
    {"VA": 1, "kVA": 1e3, "MVA": 1e6},
    {"J": 1, "kJ": 1e3, "MJ": 1e6, "Wh": 3.6e3, "kWh": 3.6e6, "MWh": 3.6e9},
    {
        "\u03bcm": 1e-6, "um": 1e-6, "mm": 1e-3, "cm": 1e-2, "dm": 0.1, "m": 1,
        "km": 1e3, "in": 0.0254, "inch": 0.0254, '"': 0.0254, "ft": 0.3048,
    },
    {"mm2": 1e-6, "cm2": 1e-4, "m2": 1, "qm": 1, "ft2": 0.09290304},
    {
        "mm3": 1e-9, "cm3": 1e-6, "ml": 1e-6, "dm3": 1e-3, "l": 1e-3,
        "liter": 1e-3, "litre": 1e-3, "m3": 1,
    },
    {
        "l/h": 1 / 3.6e6, "l/min": 1 / 6e4, "l/s": 1e-3, "m3/h": 1 / 3.6e3,
        "m3/min": 1 / 60, "m3/s": 1, "cfm": 4.719474432e-4,
    },
    {
        "mg": 1e-6, "g": 1e-3, "kg": 1, "t": 1e3, "oz": 0.028349523125,
        "lb": 0.45359237, "lbs": 0.45359237,
    },
    {"N": 1, "kN": 1e3, "MN": 1e6},
    {"Nm": 1, "kNm": 1e3},
    {"mV": 1e-3, "V": 1, "VAC": 1, "VDC": 1, "kV": 1e3, "MV": 1e6},
    {"\u03bcA": 1e-6, "uA": 1e-6, "mA": 1e-3, "A": 1, "kA": 1e3},
    {"mAh": 1e-3, "Ah": 1},
    {
        "m\u03a9": 1e-3, "\u03a9": 1, "Ohm": 1, "k\u03a9": 1e3, "kOhm": 1e3,
        "M\u03a9": 1e6, "MOhm": 1e6,
    },
    {"Hz": 1, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9},
    {"rpm": 1, "1/min": 1, "min-1": 1, "/min": 1, "U/min": 1},
    {
        "ms": 1e-3, "s": 1, "sec": 1, "seconds": 1, "Sekunden": 1, "min": 60,
        "minutes": 60, "Minuten": 60, "h": 3600, "hours": 3600, "Stunden": 3600,
        "d": 86400, "days": 86400, "Tage": 86400,
    },
    {"mm/s": 1e-3, "m/min": 1 / 60, "m/s": 1, "km/h": 1 / 3.6},
    {"\u00b0C": 1, "\u00b0F": 5 / 9},
    {"K": 1},
    {"%": 1, "percent": 1, "Prozent": 1, "\u2030": 0.1},
)  # fmt: skip
_ZERO = {"\u00b0F": -160 / 9}  # What has to be added after the factor.

_SIZES = {
    unit: (number, size)
    for number, units in enumerate(_QUANTITIES)
    for unit, size in units.items()
}


def read_number(text: str, unit: str | None = None) -> float | None:
    """Return the first number of *text* in *unit*.

    A number without a unit already counts in *unit*.  The result is None if there
    is no number, if only a part of it can be read, or if it has a unit that cannot
    be converted.
    """
    text = _LEADING_DASH.sub("-", text.translate(_MINUS))
    text = _GROUPS.sub(lambda m: m[1] + re.sub(r"\D", "", m[2]), text)
    match = _NUMBER.search(text)
    if match is None:
        return None
    number, rest = _value(match[0]), text[match.end() :]
    if power := _POWER.match(rest):
        exponent = power[1] or unicodedata.normalize("NFKC", power[2])
        number = _value(f"{match[0]}e{exponent.translate(_MINUS)}")
        rest = rest[power.end() :]
    if number is None or not math.isfinite(number) or _GOES_ON.match(rest):
        return None
    found = _unit_after(rest) if unit else ""
    return _converted(number, found, _plain_unit(unit or "")) if found else number


def _value(number: str) -> float | None:
    """Return the value of a number with points and commas, or None.

    ``1.234,5`` and ``1.234.567`` show that the first sign separates thousands.  A
    single sign always separates decimals, because ``1.234`` can mean both.
    """
    digits, _, exponent = number.lower().partition("e")
    signs = re.findall(r"[.,]", digits)
    whole, last, part = digits.rpartition(signs[-1]) if signs else (digits, "", "")
    if len(signs) > 1:
        if signs[-1] == signs[0]:
            whole, last, part = digits, "", ""
        if not _THOUSANDS.fullmatch(whole):  # no number, e.g. a version 1.2.3
            return None
    plain = re.sub(r"[.,]", "", whole) + (f".{part}" if last else "")
    return float(f"{plain}e{exponent or 0}")


def _unit_after(rest: str) -> str:
    """Return what stands where the unit of a number has to be."""
    more = _MORE.match(rest)
    rest = rest[more.end() :] if more else rest
    rest = re.sub(r"^\s*\N{DEGREE SIGN}\s*", "\N{DEGREE SIGN}", rest).strip()
    if rest.startswith("1/"):  # 1/min
        return _plain_unit(rest.split()[0])
    return _plain_unit(_UNIT_ENDS.split(rest, maxsplit=1)[0])


def _plain_unit(unit: str) -> str:
    """Return *unit* in one spelling, e.g. ``m3/h`` for ``m\N{SUPERSCRIPT THREE}/h``."""
    plain = unicodedata.normalize("NFKC", unit).translate(_MINUS)
    return re.sub(r"\(.*|[\s\u00b7\u22c5*]", "", plain).rstrip(".,;")


def _converted(number: float, found: str, wanted: str) -> float | None:
    """Return *number* in the unit *wanted*, or None if that is not possible."""
    if found.casefold() == wanted.casefold() and _known(found) == _known(wanted):
        return number
    one, other = _known(found), _known(wanted)
    if one is None or other is None or _SIZES[one][0] != _SIZES[other][0]:
        return None
    base = number * _SIZES[one][1] + _ZERO.get(one, 0)
    # Twelve digits are more than a document has, and they hide rounding errors.
    return float(f"{(base - _ZERO.get(other, 0)) / _SIZES[other][1]:.12g}")


def _known(unit: str) -> str | None:
    """Return the name of *unit* in the table, also if its letters differ in case."""
    if unit in _SIZES:
        return unit
    alike = [name for name in _SIZES if name.casefold() == unit.casefold()]
    return alike[0] if len(alike) == 1 else None
