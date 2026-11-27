"""Parameter values of datasheets, manuals and requests, with page and quote. No LLM, no network.

    from design_ingest import find_values
    for v in find_values("datasheet.pdf"):
        print(v["key"], v["raw"], v["unit"], v["page"], v["quote"])

A line that holds a keyword of a rule is read for a value after the keyword. The lines are
those of the page text, then the two-cell rows of its tables. ``raw`` is the value as written:
nothing is converted or calculated. The search misses unusual wording and complex tables: a
value it did not find is not a value the document does not have.

Rules: ``value_rules.RULES`` (BESS tender parameters) or your own, see ``load_rules``. Any
object with the attributes of ``Rule`` works as a rule.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable

from pydantic import BaseModel, ConfigDict

from .value_rules import RULES

EXTRACTOR = "rules-1"
NUMERIC_TYPES = {"number", "integer"}
# table rows: page number -> (section of the table or "", label and value)
TableRows = dict[int, list[tuple[str, str]]]


class Rule(BaseModel):
    """What to look for."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    type: str  # number, integer, choice, list, boolean, text
    unit: str | None = None
    choices: list[str] | None = None
    conditions: list[str] = []  # stage (BOL/EOL), point (DC/AC/POI), temp_c
    keywords: list[str] = []  # "^Weight": the bare label at the start of a line


Rules = dict[str, Rule]


def load_rules(source: str | Path | Iterable[dict] | None = None) -> Rules:
    """Rules by key: the default ones, a JSON file or a list of dicts."""
    if source is None:
        source = RULES
    elif isinstance(source, (str, Path)):
        source = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    return {entry["key"]: Rule(**entry) for entry in source}


# --- units and numbers -------------------------------------------------------

# unit -> other ways to write it, and units of the same kind
_KINDS = [
    {"W", "kW", "MW", "GW"}, {"Wh", "kWh", "MWh", "GWh"}, {"VA", "kVA", "MVA"}, {"V", "kV"},
    {"A", "kA"}, {"mm", "cm", "m"}, {"kg", "t"}, {"h"}, {"%"}, {"degC"}, {"dBA"},
]
_ALIASES = {
    "°C": "degC", "° C": "degC", "℃": "degC", "˚C": "degC", "dB(A)": "dBA",
    "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "tonne": "t", "tonnes": "t", "T": "t",
    # "ton" alone is left out: a US or UK ton is not 1000 kg
    "Tons": "t", "tons": "t",
    "Vdc": "V", "VDC": "V", "Vac": "V", "VAC": "V",
}


def spellings(unit: str) -> dict[str, str]:
    """Every way to write a unit of the same kind -> its short name."""
    kind = next((k for k in _KINDS if unit in k), set())
    names = {name: name for name in kind}
    return names | {text: name for text, name in _ALIASES.items() if name in kind}


def parse_number(raw: str) -> float | None:
    """The number, or None if the text is not one number or can be read two ways."""
    text = re.sub(r"[^\S\r\n]", " ", raw).strip().replace(chr(0x2212), "-")
    sign = 1.0
    if text[:1] in ("+", "-"):
        sign = -1.0 if text[0] == "-" else 1.0
        text = text[1:]
    if not re.fullmatch(r"\d(?:[\d .,]*\d)?", text, flags=re.ASCII):
        return None
    marks = [char for char in text if char in ".,"]
    if not marks:
        whole, fraction = text, ""
    elif marks.count(marks[-1]) > 1:  # 1,500,000: all of them separate thousands
        whole, fraction = text, ""
    else:
        whole, fraction = text.split(marks[-1])
        # "1,500" is 1.5 in one country and 1500 in another
        if len(marks) == 1 and " " not in text and len(fraction) == 3:
            if len(whole) <= 3 and whole != "0":
                return None
    separators = {char for char in whole if not char.isdigit()}
    if len(separators) > 1:
        return None
    if separators:
        separator = re.escape(separators.pop())
        if not re.fullmatch(rf"[1-9]\d{{0,2}}(?:{separator}\d{{3}})+", whole):
            return None
        whole = re.sub(separator, "", whole)
    if not re.fullmatch(r"\d+", whole) or (fraction and not re.fullmatch(r"\d+", fraction)):
        return None
    return sign * float(f"{whole}.{fraction or 0}")


def two_readings(raw: str) -> set[float]:
    """Both numbers behind a text like "1,500"; empty for any other text."""
    match = re.fullmatch(r"([1-9]\d{0,2})[.,](\d{3})", raw.strip(), flags=re.ASCII)
    if not match:
        return set()
    whole, rest = match.groups()
    return {float(f"{whole}.{rest}"), float(whole + rest)}


_SIGN = "+\\-" + chr(0x2212) + chr(0x2013)
# 1 500 | 1,500.5 | 2.5 | -30
_NUM = rf"(?:(?<![\w.,])[{_SIGN}])?(?<![\d.,])(?:\d{{1,3}}(?: \d{{3}})+|\d+(?:[.,]\d+)*)"
_YES = re.compile(r"\b(required|needed|necessary|yes)\b", re.IGNORECASE)
_NO = re.compile(r"\b(not required|not needed|no external|none|no)\b", re.IGNORECASE)
# a label that starts with one of these belongs to a part, not to the whole container
_PART = re.compile(r"\b(cell|module|pack|rack|cabinet|pcs|transformer)\b", re.IGNORECASE)
_WHOLE_UNIT_ONLY = {"container_energy_capacity", "container_dc_voltage_max", "container_length",
                    "container_width", "container_height", "container_weight"}
_DIMENSIONS = {"container_length", "container_width", "container_height"}
# a length written after one of these is the length of that item: "wire rope, length >8m"
_ITEM = re.compile(r"\b(sling|rope|cable|wire|cord|hose|pipe)\b", re.IGNORECASE)
# "noise is greater than 70 dBA, wear earplugs": a threshold of a warning, not a rating
_THRESHOLD = re.compile(r"\b(greater than|more than|higher than|exceed\w*|above)\b", re.IGNORECASE)
# "air duct", "air inlet": a thing that carries air, not a way of cooling
_AIR_PART = r"(?!\s+(?:duct|inlet|outlet|hole|vent|filter)s?\b)"
# "43000 kg ± 50 kg", "461±5kg": a tolerance after a number is not a value of its own.
# "±750 V" has no number before it and stays.
_TOLERANCE = re.compile(
    r"(?<=\d)(?P<own>\s?(?:kWh|MWh|dBA|kg|kW|kV|mm|cm|°C|℃|V|m|t|%))?\s*(?:±|\+/-)\s*\d+(?:[.,]\d+)?"
    r"(?(own)(?:\s?(?:kWh|MWh|dBA|kg|kW|kV|mm|cm|°C|℃|V|m|t|%)(?![^\W_]))?)")
# "3P5W", "3Ph 4W": phases and wires of a supply, not watts
_WIRING = re.compile(r"\b[13]\s?(?:Ph|P|Φ)\s?[2-5]\s?W\b")
# "(Pack)", "(Battery compartment Interior)": the value is of that part
_PART_NOTE = re.compile(
    r"[(（]\s*(?:battery\s+)?(?:cell|module|pack|rack|compartment)s?(?:\s+interior)?\s*[)）]",
    re.IGNORECASE)
_AMBIENT = {"ambient_temp_min", "ambient_temp_max"}
# "auxiliary 480 VAC", "AC voltage hazard: exposure to 480 VAC": not the AC voltage of the unit
_NOT_MAIN_AC = re.compile(r"\b(auxiliary|aux|hazard)\b", re.IGNORECASE)
# A captioned table of a manual that gives a weight below this belongs to a part, and so do
# its other values of the whole container
_LIGHTEST_CONTAINER_KG = 500
_TABLE_CAPTION = re.compile(r"^table\s*\d+(?:[-.]\d+)*\b", re.IGNORECASE)
_HEADING = re.compile(r"^\d+(?:\.\d+)+\s+[^\W\d]")
# A manual describes its parts in sections of their own: what stands there is not a value of
# the container. Only a heading or caption that names the part itself counts, so that
# "6.3 Cable connection of the battery rack" stays a section about the system.
_PART_NAME = r"(?:cell|module|pack|cluster|rack|(?:hv|high[- ]voltage)\s+box)"
_PART_HEADING = re.compile(
    rf"^\d+(?:\.\d+)+\s+(?:battery\s+|energy\s+storage\s+)?{_PART_NAME}"
    r"(?:\s+(?:technical\s+)?(?:parameters|specifications?))?$", re.IGNORECASE)
_PART_CAPTION = re.compile(
    rf"\b{_PART_NAME}\s+(?:technical\s+)?(?:parameters|specifications?)$", re.IGNORECASE)
_SYSTEM_WORD = re.compile(r"\b(and|container|system)\b", re.IGNORECASE)
# "3 Storage and handling": a chapter heading ends the section of a part too
_CHAPTER = re.compile(r"^\d{1,2}\s+[A-Z][a-z]+(?:\s+[A-Za-z-]+){0,6}$")
_OF_THE_CONTAINER = _WHOLE_UNIT_ONLY | {
    "ambient_temp_min", "ambient_temp_max", "noise_level", "ingress_protection", "cooling_type",
    "comm_protocol", "comm_interface", "comm_media", "container_ac_voltage",
    "aux_supply_voltage", "aux_power_demand", "round_trip_efficiency"}
# one nominal voltage is asked for: the ends of "607 V ~ 759 V" are limits, not that voltage
_NOT_FROM_A_RANGE = {"container_ac_voltage", "aux_supply_voltage"}
# what stands between the two ends of a range: "1164~1497", "-20 to 50"
_BETWEEN = r"\s*(?:~|…|\.\.\.?|to\b|[-–])\s*"
# a line that is itself a value: "≤75 dB", "IP55-...", "-30 to 50"
# a line of a table of contents: "5.7 Ethernet connection ........ 65"
_CONTENTS_LINE = re.compile(r"(?:\.\s?){5,}\s*\d+$")
_STARTS_WITH_VALUE = re.compile(rf"(?:[≤≥<>~]\s*)?[{_SIGN}]?\d|IP\s?\d|NEMA\s?\d")


@dataclass(frozen=True)
class Hit:
    param_key: str
    raw: str
    unit: str | None
    condition: tuple[tuple[str, str], ...]
    quote: str


# --- where the keywords are --------------------------------------------------

def _word(text: str) -> str:
    return rf"(?<![^\W_]){re.escape(text)}(?![^\W_])"


def _keyword_places(rules: Rules, line: str) -> list[tuple[int, int, list[str]]]:
    """(start, end, rules). A longer keyword wins over a shorter one inside it."""
    found: dict[tuple[int, int], list[str]] = {}
    for rule in rules.values():
        for keyword in rule.keywords:
            flags = 0 if keyword.isupper() else re.IGNORECASE  # RTE is not "rte"
            if keyword.startswith("^"):
                # the bare label at the start of a line: "Weight 45 t", not "Weight of ..."
                pattern = rf"^{re.escape(keyword[1:])}(?=\s*(?:[:(≤≥<~≈\d]|$))"
            else:
                pattern = _word(keyword)
            for match in re.finditer(pattern, line, flags):
                keys = found.setdefault(match.span(), [])
                if rule.key not in keys:
                    keys.append(rule.key)
    chosen: list[tuple[int, int, list[str]]] = []
    for (start, end), keys in sorted(found.items(), key=lambda i: i[0][0] - i[0][1]):
        if all(end <= first or start >= last for first, last, _ in chosen):
            chosen.append((start, end, keys))
    return sorted(chosen)


# --- numbers -----------------------------------------------------------------

def _unit_pattern(unit: str) -> str:
    names = sorted(spellings(unit), key=len, reverse=True)
    parts = [re.escape(name) + ("" if name == "%" else r"(?![^\W_])") for name in names]
    dash = "-?" if unit == "h" else ""  # "4-hour"
    return rf"\s*{dash}\s*(?P<unit>{'|'.join(parts)})"


def _numbers(text: str, unit: str) -> list[tuple[re.Match, str]]:
    """Numbers followed by a unit of the right kind -> (match, canonical unit)."""
    names = spellings(unit)
    pattern = rf"(?P<number>{_NUM}){_unit_pattern(unit)}"
    return [(m, names[m["unit"]]) for m in re.finditer(pattern, text)]


def _label_unit(line: str, unit: str) -> tuple[str, str] | None:
    """Table style "Weight (kg) 36 000": the unit is in the label, the number follows.

    The unit stands first in its brackets, other words may follow a comma: "(kW, peak) 40".
    Two numbers after the label ("40/55", "10~20") give nothing: which one is meant is not known.
    """
    names = spellings(unit)
    for written in sorted(names, key=len, reverse=True):
        brackets = rf"[(\[]\s*{re.escape(written)}\s*(?:,[^()\[\]]*)?[)\]]"
        match = re.search(rf"{brackets}\s*:?\s*(?:[≤≥<>~≈]\s*)?(?P<number>{_NUM})", line)
        if match and not re.match(rf"(?:{_BETWEEN}|\s*/\s*)\d", line[match.end():]):
            return match["number"], names[written]
    return None


def _upper_bound(text: str, unit: str) -> tuple[str, str] | None:
    """"(Vdc) 1164~1497" or "1164 V ~ 1497 V" -> the higher end of the range and its unit."""
    names = spellings(unit)
    low_unit = _unit_pattern(unit).replace("<unit>", "<first>")
    match = re.search(rf"(?P<low>{_NUM})(?:{low_unit})?{_BETWEEN}(?P<high>{_NUM})", text)
    if not match or _magnitude(match["high"]) <= _magnitude(match["low"]):
        return None
    after = re.match(_unit_pattern(unit), text[match.end():])
    if after:
        return match["high"], names[after["unit"]]
    for written in sorted(names, key=len, reverse=True):  # the unit is in the label
        if re.search(rf"[(\[]\s*{re.escape(written)}\s*[)\]]", text[:match.start()]):
            return match["high"], names[written]
    return None


def _range(text: str, unit: str) -> tuple[str, str, str] | None:
    """"-30 to 50 degC" -> (low, high, unit)."""
    names = spellings(unit)
    first = rf"(?P<low>{_NUM})(?:{_unit_pattern(unit).replace('<unit>', '<first>')})?"
    dash = r"(?<=\s)[-–](?=\s)"  # a dash only with spaces around: "-35 °C - 55 °C"
    pattern = rf"{first}\s*(?:to|\.\.\.?|…|~|{dash})\s*(?P<high>{_NUM}){_unit_pattern(unit)}"
    match = re.search(pattern, text)
    return (match["low"], match["high"], names[match["unit"]]) if match else None


_TIMES = r"\s*[x×*]\s*"


def _magnitude(raw: str) -> float:
    """Only to see which side is longer; "6,058" counts as the larger reading."""
    number = parse_number(raw)
    return number if number is not None else max(two_readings(raw), default=0.0)


def _ordered_sides(line: str, numbers: tuple[str, ...]) -> tuple[str, str, str] | None:
    """(length, width, height) by the order written in the label, e.g. "W x H x D".

    No order written, or letters that do not describe three sides: None, nothing is guessed.
    With W and D but no L, the longer of the two is taken as the length.
    """
    label = re.search(_TIMES.join([r"(?<![^\W\d_])([LWHD])(?![^\W\d_])"] * 3), line)
    if not label:
        return None
    sides = dict(zip(label.groups(), numbers))
    if len(sides) != 3 or "H" not in sides:
        return None
    if "L" in sides:
        other = sides.get("W", sides.get("D"))
        return sides["L"], other, sides["H"]
    length, width = sorted((sides["W"], sides["D"]), key=_magnitude, reverse=True)
    return length, width, sides["H"]


def _size(text: str) -> tuple[str, str, str, str] | None:
    """"(L x W x H) 6 058 x 2 438 x 2 896 mm" -> (length, width, height, unit)."""
    names = spellings("mm")
    sides = _TIMES.join(rf"({_NUM})(?:\s*(?:mm|cm|m))?" for _ in range(3))
    match = re.search(rf"{sides}(?<=[a-z\d])", text)
    if not match:
        return None
    units = re.findall(r"(?<![^\W\d_])(mm|cm|m)(?![^\W_])", match.group())
    # "(W×H×D)(mm)", "(W*D*H mm,w/o inverter)"
    order = rf"(?:{_TIMES.join(['[LWHD]'] * 3)}\s+)?"
    units = units or re.findall(rf"[(\[]\s*{order}(mm|cm|m)\s*[,)\]]", text)
    ordered = _ordered_sides(text, match.groups())
    return (*ordered, names[units[-1]]) if units and ordered else None


# --- conditions --------------------------------------------------------------

def _condition(rule: Rule, clause: str) -> tuple[tuple[str, str], ...]:
    found = []
    if "stage" in rule.conditions:
        stages = {"BOL": r"\bBOL\b|beginning of life", "EOL": r"\bEOL\b|end of life"}
        here = [name for name, text in stages.items() if re.search(text, clause, re.IGNORECASE)]
        if len(here) == 1:
            found.append(("stage", here[0]))
    if "point" in rule.conditions:
        here = [name for name in ("DC", "AC", "POI") if re.search(_word(name), clause)]
        if len(here) == 1:
            found.append(("point", here[0]))
    if "temp_c" in rule.conditions:
        match = re.search(rf"({_NUM})\s*(?:°\s*C|℃|degC)", clause)
        if match:
            found.append(("temp_c", match[1].lstrip("+")))
    return tuple(found)


# --- one rule on one line -----------------------------------------------

def _next_column(line: str, first: Hit, second: Hit) -> bool:
    """Only the first unit, spaces and signs between the two numbers."""
    units = "|".join(sorted(map(re.escape, spellings(first.unit)), key=len, reverse=True))
    between = rf"{re.escape(first.raw)}\s*(?:{units})\s*[≤≥<>/|]*\s*{re.escape(second.raw)}"
    return re.search(between, line) is not None


def _number_hits(rule: Rule, text: str, line: str) -> list[Hit]:
    # a comma inside brackets does not split: "(BOL, DC)"
    clauses = [c for c in re.split(r";|,\s(?![^()]*\))|\s/\s", text)
               if _numbers(c, rule.unit)]
    hits = []
    for clause in clauses:
        around = clause if len(clauses) > 1 else line
        for match, unit in _numbers(clause, rule.unit):
            hits.append(Hit(rule.key, match["number"], unit,
                            _condition(rule, around), line))
    if rule.unit == "h":  # "2/4-hour", "2-8 hours": two durations
        pair = re.search(rf"(?<![\d.,])(\d+)\s*[/\-–]\s*(\d+){_unit_pattern('h')}", text)
        if pair:
            unit = spellings("h")[pair["unit"]]
            return [Hit(rule.key, raw, unit, (), line) for raw in pair.group(1, 2)]
    if hits:
        # a second number under the same condition is kept only if it stands in the next
        # column ("34.5 t ≤ 29.5 t"), not in a remark ("2000 m (optional: 4000 m)")
        kept: dict[tuple, list[Hit]] = {}
        for hit in hits:
            same = kept.setdefault(hit.condition, [])
            if not same or _next_column(line, same[-1], hit):
                same.append(hit)
        return [hit for group in kept.values() for hit in group]
    in_label = _label_unit(line, rule.unit)
    if in_label:
        raw, unit = in_label
        return [Hit(rule.key, raw, unit, _condition(rule, line), line)]
    return []


def _choices_in(rule: Rule, text: str) -> list[tuple[str, str]]:
    """(choice, as written). Short capital names (CAN) must be written in capitals."""
    found = []
    for choice in rule.choices:
        if choice.isdigit():  # a frequency: "50 Hz", "50Hz", "50/60 Hz"
            flags = 0
            pattern = rf"(?<![\w.,]){choice}(?=\s*(?:/\s*\d+\s*)?Hz)"
        else:  # "IEC 61850" is also written "IEC61850"
            flags = 0 if choice.isupper() else re.IGNORECASE
            spaced = r"\s?".join(map(re.escape, choice.split()))
            pattern = rf"(?<![^\W_]){spaced}(?![^\W_])"
            if choice == "air":
                pattern += _AIR_PART
        match = re.search(pattern, text, flags)
        if match:
            found.append((choice, match.group()))
    return found


def _word_hits(rule: Rule, text: str, line: str) -> list[Hit]:
    if rule.key == "ingress_protection":  # one line may rate several parts
        ratings = re.findall(r"\bIP\s?\d{2}[A-Z]?\b|\bNEMA\s?\d[A-Z]*\b", line)
        return [Hit(rule.key, rating, None, (), line) for rating in ratings]
    raw = None
    if rule.type == "choice":
        # two choices on one line ("liquid + forced air"): the engineer decides
        in_line = _choices_in(rule, line)
        found = (_choices_in(rule, text) or in_line) if len(in_line) <= 1 else []
        both = rule.key == "grid_frequency" and re.search(r"50\s*(/|or)\s*60", line)
        raw = found[0][1] if len(found) == 1 and not both else None
    elif rule.type == "list":
        found = _choices_in(rule, line)
        raw = ", ".join(written for _, written in found) or None
    elif rule.type == "boolean":
        raw = "no" if _NO.search(text) else "yes" if _YES.search(text) else None
    else:  # free text: what is written after the keyword and a colon
        match = re.match(r"[^:]{0,40}:\s*(.+)", text)
        raw = match[1].strip(" .;") if match else None
    return [Hit(rule.key, raw, None, (), line)] if raw else []


def _of_a_part(key: str, line: str) -> bool:
    if not _PART_NOTE.search(line):
        return False
    if key == "ingress_protection":  # "IP55 / IP67 (pack)": left to the engineer
        return len(re.findall(r"\bIP\s?\d{2}", line)) < 2
    return key in _WHOLE_UNIT_ONLY | _AMBIENT | {"noise_level"}


def _line_hits(rules: Rules, line: str) -> list[Hit]:
    """Findings of one line; the quote is the line as written."""
    plain = _WIRING.sub("", _TOLERANCE.sub(lambda m: m["own"] or "", line))
    # "25±5 °C" is a range around a point, neither end of the ambient range
    skip = _AMBIENT if _TOLERANCE.search(line) else set()
    return [replace(hit, quote=line) for hit in _plain_hits(rules, plain)
            if hit.param_key not in skip and not _of_a_part(hit.param_key, plain)]


def _plain_hits(rules: Rules, line: str) -> list[Hit]:
    places = _keyword_places(rules, line)
    hits: list[Hit] = []
    for index, (start, end, keys) in enumerate(places):
        stop = places[index + 1][0] if index + 1 < len(places) else len(line)
        text = line[end:stop]
        size = _size(line) if "container_length" in keys and len(keys) == 3 else None
        for position, key in enumerate(keys):
            rule = rules[key]
            if key in _WHOLE_UNIT_ONLY and _PART.search(line[:start]):
                continue
            if key in _DIMENSIONS and _ITEM.search(line[:start]):
                continue
            if key == "noise_level" and _THRESHOLD.search(line):
                continue
            if size:
                hits.append(Hit(key, size[position], size[3], (), line))
                continue
            if key.startswith("ambient_temp") and len(keys) == 2:
                found = _range(text, rule.unit)
                if found:
                    raw = found[0] if key.endswith("min") else found[1]
                    hits.append(Hit(key, raw, found[2], (), line))
                continue
            if len(keys) > 1:  # a shared keyword is only for a range or a size
                continue
            if key in _NOT_FROM_A_RANGE and _upper_bound(text, rule.unit):
                continue
            # a voltage range answers "maximum DC voltage" with its higher end
            upper = _upper_bound(text, rule.unit) if key == "container_dc_voltage_max" else None
            if upper:
                hits.append(Hit(key, upper[0], upper[1], (), line))
            elif rule.type in NUMERIC_TYPES:
                # "4 h discharge duration": the number may stand before the keyword
                found_here = _number_hits(rule, text, line)
                if not found_here and len(places) == 1:
                    found_here = _number_hits(rule, line, line)
                if key == "container_ac_voltage":
                    found_here = [hit for hit in found_here
                                  if not _NOT_MAIN_AC.search(line[:line.find(hit.raw, end)])]
                hits += found_here
            else:
                hits += _word_hits(rule, text, line)
    return hits


# --- documents ---------------------------------------------------------------

def _neighbour_hits(rules: Rules, lines: list[str], number: int) -> list[Hit]:
    """A line that is only a label: its value stands on the lines next to it."""
    label = lines[number]

    def free(index: int) -> str:
        """The line at `index` if it exists and holds no keyword of its own."""
        if not 0 <= index < len(lines) or _keyword_places(rules, lines[index]):
            return ""
        return lines[index]

    above, below = free(number - 1), free(number + 1)
    # a two line table cell with the label in the middle: both neighbours are values
    if _STARTS_WITH_VALUE.match(above) and _STARTS_WITH_VALUE.match(below):
        upper = _line_hits(rules, f"{label} {above}")
        lower = _line_hits(rules, f"{label} {below}")
        return [replace(hit, quote=f"{above} {label}") for hit in upper] + lower
    if not below:
        return []
    found = _line_hits(rules, f"{label} {below}")
    third = free(number + 2)
    if not found and third.startswith("("):  # label / numbers / "(W×H×D)(mm)"
        found = _line_hits(rules, f"{label} {below} {third}")
    return found


def _table_blocks(lines: list[str]) -> list[range]:
    """Lines under each table caption, up to the next caption or numbered heading."""
    blocks = []
    for start, line in enumerate(lines):
        if _TABLE_CAPTION.match(line):
            end = next((i for i in range(start + 1, len(lines))
                        if _TABLE_CAPTION.match(lines[i]) or _HEADING.match(lines[i])), len(lines))
            blocks.append(range(start, end))
    return blocks


def _too_light(hit: Hit) -> bool:
    # only a plain whole number: "1.250 kg" may be a thousand and a quarter
    if hit.param_key != "container_weight" or not hit.raw.isdigit():
        return False
    return int(hit.raw) * (1000 if hit.unit == "t" else 1) < _LIGHTEST_CONTAINER_KG


def _part_lines(lines: list[str], carried: bool) -> tuple[set[int], bool]:
    """(numbers of the lines under a heading or caption of a part, section still open).

    ``carried``: such a section was open at the end of the page before. It is carried over
    one page only, so that a missed end cannot silently empty the rest of a document.
    """
    found: set[int] = set()
    inside, opened_here = carried, False
    for number, line in enumerate(lines):
        if _PART_HEADING.match(line):
            inside = opened_here = True
        elif _HEADING.match(line) or _CHAPTER.match(line):
            inside = opened_here = False
        if inside:
            found.add(number)
    for block in _table_blocks(lines):
        caption = lines[block.start]
        if _PART_CAPTION.search(caption) and not _SYSTEM_WORD.search(caption):
            found.update(block)
    return found, inside and opened_here


def _split_page_hits(rules: Rules, page: str,
                     carried: bool = False) -> tuple[list[Hit], list[Hit], bool]:
    """(findings, findings left out as those of a part, section of a part still open)."""
    lines = [line.strip() for line in page.splitlines() if line.strip()]
    lines = [line for line in lines if not _CONTENTS_LINE.search(line)]
    hits: list[tuple[int, Hit]] = []
    for number, line in enumerate(lines):
        found = _line_hits(rules, line)
        places = _keyword_places(rules, line)
        if not found and len(places) == 1 and not line[places[0][1]:].strip(" :"):
            found = _neighbour_hits(rules, lines, number)
        hits += [(number, hit) for hit in found]
    parts = [block for block in _table_blocks(lines)
             if any(number in block and _too_light(hit) for number, hit in hits)]
    in_section, still_open = _part_lines(lines, carried)
    kept: list[Hit] = []
    dropped: list[Hit] = []
    for number, hit in hits:
        of_part = (hit.param_key in _WHOLE_UNIT_ONLY | {"ingress_protection"}
                   and any(number in block for block in parts))
        of_part = of_part or (hit.param_key in _OF_THE_CONTAINER and number in in_section)
        (dropped if of_part else kept).append(hit)
    return list(dict.fromkeys(kept)), dropped, still_open


def page_hits(rules: Rules, page: str) -> list[Hit]:
    """Findings of one page read on its own."""
    return _split_page_hits(rules, page)[0]


def table_hits(rules: Rules, rows: list[tuple[str, str]],
               in_text: list[Hit]) -> list[Hit]:
    """What the table rows of a page add to the findings of its text.

    The section of a row is not searched or quoted: it only tells that the row belongs to a
    part ("Battery cell"), and the quote must stand on the page as written.
    """
    def same(hit: Hit) -> tuple:
        return hit.param_key, "".join(hit.raw.split()), hit.unit

    seen = {same(hit) for hit in in_text}
    added = []
    for section, row in rows:
        part = _PART.search(section)
        for hit in _line_hits(rules, row):
            if same(hit) in seen or (part and hit.param_key in _WHOLE_UNIT_ONLY):
                continue
            seen.add(same(hit))
            added.append(hit)
    return added


def label_value_rows(tables: Iterable) -> TableRows:
    """Table rows with exactly two filled cells. With more cells (several models in columns)
    it is not known which value is meant, so such rows give nothing.

    The first row of a table is often reported as its ``columns``, so it is read too.
    """
    found: TableRows = {}
    for table in tables:
        if table.page is None:
            continue
        for row in [table.columns, *table.rows]:
            cells = [" ".join(str(cell).split()) for cell in row if cell is not None]
            cells = [cell for cell in cells if cell]
            if len(cells) != 2:
                continue
            # the section stands before the label: "DC side > Cell type"
            section, _, label = cells[0].rpartition(" > ")
            found.setdefault(table.page, []).append((section, f"{label} {cells[1]}"))
    return found


def page_text(path: str | Path, page: int) -> str | None:
    """Text of one page (from 1), or None if there is no such page.

    PDF text is read as ``ingest`` reads it (doubled letters and glued words repaired) but
    the table areas stay in. A .txt file has its pages split by form feeds.
    """
    path = Path(path)
    if path.suffix.lower() == ".txt":
        pages = path.read_text(encoding="utf-8-sig").split("\f")
        return pages[page - 1] if 1 <= page <= len(pages) else None
    import pdfplumber

    from .parsers.pdf import _clean, _extract_text

    with pdfplumber.open(path) as pdf:
        if not 1 <= page <= len(pdf.pages):  # page 0 would silently read the last one
            return None
        return _clean(_extract_text(pdf.pages[page - 1]))


def search_pages(rules: Rules, read: Callable[[int], str | None],
                 tables: TableRows | None = None) -> list[dict[str, Any]]:
    """Values of one document. ``read`` gives the text of a page from 1, None after the last."""
    values, page, in_part = [], 1, False
    while (text := read(page)) is not None:
        in_text, of_parts, in_part = _split_page_hits(rules, text, in_part)
        # what was left out of the text must not come back from the table rows
        in_tables = table_hits(rules, (tables or {}).get(page, []), in_text + of_parts)
        for source, hits in (("text", in_text), ("table", in_tables)):
            for hit in hits:
                values.append({"key": hit.param_key, "raw": hit.raw, "unit": hit.unit,
                               "condition": dict(hit.condition), "page": page,
                               "quote": hit.quote, "source": source})
        page += 1
    return values


def find_values(path: str | Path, rules: Rules | None = None,
                cache_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Values of a PDF or text file (pages split by form feeds)."""
    path = Path(path)
    rules = load_rules() if rules is None else rules
    tables: TableRows = {}
    if path.suffix.lower() == ".txt":
        pages = path.read_text(encoding="utf-8-sig").split("\f")
    else:
        import pdfplumber

        from .core import ingest
        from .parsers.pdf import _clean, _extract_text

        tables = label_value_rows(ingest(path, cache_dir=cache_dir).tables)
        with pdfplumber.open(path) as pdf:  # opened once, not once a page
            pages = []
            for page in pdf.pages:
                pages.append(_clean(_extract_text(page)))
                page.close()  # frees the page cache of long manuals
    return search_pages(rules, lambda n: pages[n - 1] if n <= len(pages) else None, tables)
