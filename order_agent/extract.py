"""Turn a raw WhatsApp message into 'raw lines': (product words, qty, unit).

This is the ONLY place a language model may help (see llm.py).  Whatever
produces the raw lines, the result is untrusted text: the matcher, stock check
and pricing downstream are deterministic code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

from .matcher import Matcher, prep, PLY, EDGE
from .textutil import NUMBER_WORDS

SHEET_UNITS = {"sheet", "sheets", "sht", "shts", "sheeet"}
COUNT_UNITS = {"pcs", "pc", "piece", "pieces", "pis", "ps", "nos", "no", "nag", "nug",
               "patta", "patte", "pata", "pate", "panel", "panels", "number", "numbers"}
METRE_UNITS = {"mtr", "mtrs", "m", "meter", "meters", "metre", "metres", "mt", "mts", "rm", "rmt"}
ROLL_UNITS = {"roll", "rolls"}
UNSUPPORTED_UNITS = {
    "box", "boxes", "carton", "cartons", "bundle", "bundles", "pkt", "packet", "packets", "bag",
    "bags", "dozen", "set", "sets", "pair", "pairs", "kg", "kgs", "sqft", "ft", "feet", "foot",
    "inch", "inches", "ton", "tons", "lot", "crate", "crates", "bori", "peti",
}
ALL_UNITS = SHEET_UNITS | COUNT_UNITS | METRE_UNITS | ROLL_UNITS | UNSUPPORTED_UNITS
_UNIT_ALT = "|".join(sorted(ALL_UNITS, key=len, reverse=True))
ROLL_LENGTH_M = 50  # catalogue: "22mm roll 50m"
# prices / discounts a dealer writes are NOT quantities - strip them before reading numbers
_NOT_UNIT = rf"(?!\s*(?:{_UNIT_ALT})\b)"
PRICE_RES = [re.compile(p) for p in (
    rf"(?:rate|price|bhav|bhaav|cost|mrp)\s*[:=@\-]?\s*(?:rs\.?|inr|₹)?\s*\d+(?:\.\d+)?{_NOT_UNIT}(?:\s*/-)?",
    rf"@\s*(?:rs\.?|inr|₹)?\s*\d+(?:\.\d+)?{_NOT_UNIT}",
    rf"(?:rs\.?|inr|₹)\s*\d+(?:\.\d+)?{_NOT_UNIT}",
    r"\d+(?:\.\d+)?\s*(?:rs\b\.?|rupees?|₹|/-)",
    r"\d+(?:\.\d+)?\s*%",
)]
PLY_THICKNESSES = {6.0, 12.0, 18.0}


def canonical_unit(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    w = raw.strip().lower().rstrip(".")
    if w in SHEET_UNITS:
        return "sheet"
    if w in COUNT_UNITS:
        return "count"
    if w in METRE_UNITS:
        return "metre"
    if w in ROLL_UNITS:
        return "roll"
    return w  # unsupported unit kept verbatim ("box") so we can ask about it


@dataclass
class RawLine:
    raw: str
    desc: str
    qty: Optional[float] = None
    unit: Optional[str] = None
    flags: List[str] = field(default_factory=list)


@dataclass
class Extraction:
    lines: List[RawLine] = field(default_factory=list)
    source: str = "rules"
    notes: List[str] = field(default_factory=list)


def _num(s: str) -> float:
    return float(s)


class RuleExtractor:
    def __init__(self, matcher: Matcher):
        self.m = matcher
        self.codes = set(matcher.store.code_numbers)

    # -------------------------------------------------------------- split
    @staticmethod
    def split_segments(text: str) -> List[str]:
        from .textutil import normalise
        t = normalise(text)
        out: List[str] = []
        for ln in re.split(r"[\n\r;|]+", t):
            ln = re.sub(r"^\s*(?:\(?\d{1,2}[.)]\s+|[-*•]\s+)", "", ln)
            for part in re.split(r",|\s+(?:aur|and|tatha|evam|plus)\s+|\s*&\s*|\s+\+\s+", ln):
                part = part.strip(" .!?:-")
                if part:
                    out.append(part)
        return out

    # ------------------------------------------------------ run-on lines
    def split_run_on(self, seg: str) -> List[str]:
        """'4101 SF 10 sheets 4102 SF 5 sheets' -> two lines, but ONLY if the numbers alternate
        strictly code, qty, code, qty ...  Anything else is left alone (and will be asked about)."""
        t = prep(seg)
        events = []
        for mt in re.finditer(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])(?!\s*(?:mm|millimet))", t):
            kind = "C" if mt.group(0) in self.codes and mt.group(0) != "710" else "Q"
            events.append((kind, mt.end(), mt.group(0)))
        kinds = "".join(k for k, _, _ in events)
        n_codes = kinds.count("C")
        if n_codes < 2 or kinds != "CQ" * n_codes:
            return [seg]
        out, start = [], 0
        for i in range(0, len(events), 2):
            end = events[i + 1][1]
            m = re.match(rf"\s*({_UNIT_ALT})\b", t[end:])           # swallow the unit after the quantity
            end += m.end() if m else 0
            out.append(t[start:end].strip())
            start = end
        return out

    # ------------------------------------------------------------ segment
    def parse_segment(self, seg: str) -> RawLine:
        t = prep(seg)
        for pr in PRICE_RES:
            t = pr.sub(" ", t)
        flags: List[str] = []
        # thickness / width ("12mm") stays in the description
        mm_vals = re.findall(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet(?:er|re)s?)\b", t)
        t = re.sub(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet(?:er|re)s?)\b", " ", t)

        spans = []  # (start, end, qty, unit)
        for mt in re.finditer(rf"(?<![\d.])(\d+(?:\.\d+)?)\s*({_UNIT_ALT})\b", t):
            if mt.group(1) in self.codes:
                continue
            spans.append((mt.start(), mt.end(), _num(mt.group(1)), mt.group(2)))
        taken = [(a, b) for a, b, _, _ in spans]

        def free(a, b):
            return all(b <= x or a >= y for x, y in taken)

        for mt in re.finditer(rf"\b(?:{_UNIT_ALT}|qty|quantity)\s*[:=\-]?\s*(\d+(?:\.\d+)?)\b", t):
            if mt.group(1) in self.codes or not free(mt.start(), mt.end()):
                continue
            unit_word = re.match(r"[a-z]+", mt.group(0)).group(0)
            spans.append((mt.start(), mt.end(), _num(mt.group(1)),
                          None if unit_word in ("qty", "quantity") else unit_word))
            taken.append((mt.start(), mt.end()))
        for mt in re.finditer(r"(?:\bx\s*(\d+(?:\.\d+)?)\b)|(?:\b(\d+(?:\.\d+)?)\s*x\b)", t):
            val = mt.group(1) or mt.group(2)
            if val in self.codes or not free(mt.start(), mt.end()):
                continue
            spans.append((mt.start(), mt.end(), _num(val), None))
            taken.append((mt.start(), mt.end()))

        # remove the quantity spans, then look at the bare numbers that are left
        rest = t
        for a, b, *_ in sorted(spans, reverse=True):
            rest = rest[:a] + " " + rest[b:]
        bare = [(mt.group(0), mt.start()) for mt in re.finditer(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", rest)]
        bare_vals = [v for v, _ in bare if v not in self.codes and v != "710"]

        has_known_code = any(v in self.codes for v, _ in bare)
        qty: Optional[float] = None
        unit: Optional[str] = None
        thick = list(mm_vals)
        remove_bare = set()

        is_ply = bool(re.search(r"\bply(wood|board)?\b|\bply\s*wood\b|\b710\b", rest))

        if len(spans) > 1:
            flags.append("multi_qty")
        elif len(spans) == 1:
            qty, unit = spans[0][2], canonical_unit(spans[0][3])

        if not has_known_code:
            # a bare 4xxx-6xxx number with no real code beside it is a (non-existent) product
            # code such as "4999 SF 10" - keep it in the description, never treat it as a quantity
            bare_vals = [v for v in bare_vals if not re.fullmatch(r"[4-6]\d{3}", v)]
        if is_ply and not thick and not flags:
            cand_thick = [v for v in bare_vals if _num(v) in PLY_THICKNESSES]
            if qty is not None:                      # unit-qty present -> any ply-thickness number is thickness
                if len(cand_thick) == 1 and len(bare_vals) == 1:
                    thick.append(cand_thick[0]); remove_bare.add(cand_thick[0])
                elif bare_vals:
                    flags.append("ambiguous_number")
            elif len(bare_vals) == 2 and len(cand_thick) == 1:
                thick.append(cand_thick[0]); remove_bare.add(cand_thick[0])
                other = [v for v in bare_vals if v != cand_thick[0]][0]
                qty = _num(other); remove_bare.add(other)
            elif len(bare_vals) == 1 and not cand_thick:
                qty = _num(bare_vals[0]); remove_bare.add(bare_vals[0])
            elif bare_vals:
                flags.append("ambiguous_number")
        else:
            if bare_vals and qty is None and not flags:
                if len(bare_vals) == 1:
                    qty = _num(bare_vals[0]); remove_bare.add(bare_vals[0])
                else:
                    flags.append("multi_qty")
            elif bare_vals and qty is not None:
                flags.append("multi_qty")

        if qty is None and not flags:                # "das sheet" style quantities
            mt = re.search(rf"\b({'|'.join(NUMBER_WORDS)})\s+({_UNIT_ALT})\b", rest)
            if mt:
                qty, unit = float(NUMBER_WORDS[mt.group(1)]), canonical_unit(mt.group(2))
                rest = rest[:mt.start()] + " " + rest[mt.end():]

        for v in remove_bare:
            rest = re.sub(rf"(?<![\d.]){re.escape(v)}(?![\d.])", " ", rest, count=1)
        desc = re.sub(r"\s+", " ", rest).strip()
        for v in thick:
            desc += f" {v}mm"
        return RawLine(raw=seg.strip(), desc=desc.strip(), qty=qty, unit=unit, flags=flags)

    # ------------------------------------------------------------- whole
    def extract(self, text: str) -> Extraction:
        pieces = [p for s in self.split_segments(text) for p in self.split_run_on(s)]
        segs = [self.parse_segment(s) for s in pieces]
        lines: List[RawLine] = []
        prev_base: Optional[str] = None
        prev_cat = None
        for ln in segs:
            f = self.m.features(ln.desc)
            has_thick = bool(re.search(r"\d\s*mm\b", ln.desc))
            if not f.has_signal and has_thick and prev_base and prev_cat in (PLY, EDGE):
                ln.desc = f"{prev_base} {ln.desc}"      # "plywood 18mm 25 aur 12mm 10"
                f = self.m.features(ln.desc)
            if not f.has_signal and ln.qty is None and not ln.flags:
                continue                                # chit-chat ("thanks", "urgent")
            lines.append(ln)
            if f.has_signal:
                prev_base = re.sub(r"\d+(?:\.\d+)?\s*mm\b", " ", ln.desc).strip()
                prev_cat = f.category or (EDGE if re.search(r"\bedge", ln.desc) else None)
        # merge "4101 SF" , "10 sheets" and "10 sheets" , "4101 SF"
        merged: List[RawLine] = []
        i = 0
        while i < len(lines):
            cur = lines[i]
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            if nxt is not None:
                fc = self.m.features(cur.desc).has_signal
                fn = self.m.features(nxt.desc).has_signal
                if fc and cur.qty is None and not cur.flags and not fn and nxt.qty is not None:
                    cur.desc = f"{cur.desc} {nxt.desc}".strip()
                    cur.qty, cur.unit, cur.flags = nxt.qty, nxt.unit, nxt.flags
                    cur.raw = f"{cur.raw}, {nxt.raw}"
                    i += 1
                elif (not fc) and cur.qty is not None and fn and nxt.qty is None and not nxt.flags:
                    nxt.qty, nxt.unit = cur.qty, cur.unit
                    nxt.raw = f"{cur.raw}, {nxt.raw}"
                    i += 1
                    cur = nxt
            merged.append(cur)
            i += 1
        return Extraction(lines=merged, source="rules")
