"""Deterministic catalogue matcher.

Idea: read *constraints* out of the dealer's words (design number, category,
finish, colour words, thickness) and keep only the catalogue items that satisfy
ALL of them.  Exactly one survivor -> match.  More than one -> ask.  None -> not
found.  Nothing is ever guessed, and a code that is not in catalogue.csv can
never be returned.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from .store import Item, Store, canon
from .textutil import normalise

LAMINATE, ACRYLIC, ASA, EDGE, PLY = (
    "Laminate", "Acrylic ACRO+", "ASA Acrotech", "Edge Banding", "Plywood")

# --- vocabulary ----------------------------------------------------------
PREFIX_CATEGORY = {"dl": LAMINATE, "acro": ACRYLIC, "atm": ASA, "asa": ASA, "eb": EDGE, "ply": PLY}
CATEGORY_WORDS = {
    "laminate": LAMINATE, "laminates": LAMINATE, "lam": LAMINATE, "sunmica": LAMINATE,
    "mica": LAMINATE, "acrylic": ACRYLIC, "acrylics": ACRYLIC, "acro": ACRYLIC,
    "acrotech": ASA, "asa": ASA, "atm": ASA,
    "edgeband": EDGE, "edgebanding": EDGE, "edge": EDGE, "banding": EDGE, "band": EDGE,
    "patti": EDGE, "eb": EDGE,
    "plywood": PLY, "ply": PLY, "plyboard": PLY, "dl_": LAMINATE,
}
# finish WORDS -> laminate finish code (a dealer saying "gloss" means HG)
FINISH_WORDS = {
    "gloss": "hg", "glossy": "hg", "glosy": "hg", "shiny": "hg",
    "suede": "sf", "sued": "sf",
    "matte": "sm", "matt": "sm",
    "woodgrain": "wg", "zerostone": "zs", "realoak": "ro", "silkenash": "sa",
    "leather": "lt", "rawwood": "rw",
}
# tokens that are literal catalogue suffixes
ALWAYS_SUFFIX = {"sf", "hg", "sm", "wg", "zs", "apg", "apm", "app", "aps", "apr", "asm"}
ONLY_AFTER_NUMBER_SUFFIX = {"ro", "sa", "lt", "rw", "pc"}
PHRASES = [  # applied on the normalised text, order matters
    (r"\bhigh\s*-?\s*gloss\b|\bhi\s*-?\s*gloss\b", " gloss "),
    (r"\bsuper\s*-?\s*mat+e?\b", " matte "),
    (r"\bsuede\s+finish\b", " suede "),
    (r"\bwood\s*-?\s*grain\b", " woodgrain "),
    (r"\bzero\s*-?\s*stone\b", " zerostone "),
    (r"\breal\s+oak\b", " realoak "),
    (r"\bsilken\s+ash\b", " silkenash "),
    (r"\braw\s+wood\b", " rawwood "),
    (r"\bedge\s*-?\s*band(ing)?\b", " edgeband "),
    (r"\bply\s+(wood|board)\b", " plywood "),
    (r"\bacro\s*plus\b", " acro "),
]
EXTRA_COLOURS = {  # colours we do NOT stock: a dealer asking for one must not get a guess
    "blue", "yellow", "pink", "orange", "purple", "brown", "golden", "gold", "cream", "maroon",
    "violet", "navy", "bronze", "magenta", "turquoise", "peach", "lavender", "tan", "khaki",
    "offwhite", "burgundy", "mustard", "teal", "coffee", "chocolate", "wenge", "mahogany",
}
EXTRA_SPECS = {  # product variants we do NOT stock: asking for one must never fall back to a different product
    "marine", "bwp", "bwr", "mr", "waterproof", "mdf", "hdhmr", "hdf", "veneer", "pvc", "flexible",
    "fireproof", "fr", "gurjan", "bamboo", "glass", "outdoor", "exterior", "membrane", "pu", "uv",
}
HINDI_COLOURS = {"safed": "white", "kala": "black", "kaala": "black", "lal": "red",
                 "hara": "green", "bhura": "brown", "neela": "blue", "peela": "yellow"}
FUZZY_CUTOFF = 0.84


def prep(text: str) -> str:
    """Normalise + split glued tokens (dl4101sf -> dl 4101 sf) + 4101-22 -> 4101 22mm."""
    t = normalise(text)
    t = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", t)
    t = re.sub(r"\b(\d{3,4})-(6|12|18|22|45)\b", r"\1 \2mm", t)
    return t


@dataclass
class Features:
    code_num: Optional[str] = None
    unknown_code: Optional[str] = None
    multi_codes: bool = False
    category: Optional[str] = None
    category_conflict: bool = False
    suffixes: Set[str] = field(default_factory=set)
    finishes: Set[str] = field(default_factory=set)
    tokens: Set[str] = field(default_factory=set)
    thickness: Optional[float] = None
    thickness_conflict: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def has_signal(self) -> bool:
        return bool(self.code_num or self.unknown_code or self.category or self.finishes
                    or self.suffixes or self.tokens)


@dataclass
class MatchResult:
    kind: str                       # unique | ambiguous | not_found | empty
    item: Optional[Item] = None
    candidates: List[Item] = field(default_factory=list)
    reason: str = ""
    notes: List[str] = field(default_factory=list)


class Matcher:
    def __init__(self, store: Store):
        self.store = store
        self.fuzzy_vocab = sorted(
            {w for w in (set(store.vocab) | set(FINISH_WORDS) | set(CATEGORY_WORDS) | EXTRA_COLOURS)
             if len(w) >= 5})
        self.colour_vocab = set(store.vocab) | EXTRA_COLOURS | EXTRA_SPECS

    # ------------------------------------------------------------------
    def features(self, text: str) -> Features:
        f = Features()
        t = prep(text)
        for pat, rep in PHRASES:
            t = re.sub(pat, rep, t)
        # thickness / width given with mm
        mms = {float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet(?:er|re)s?)\b", t)}
        t = re.sub(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet(?:er|re)s?)\b", " ", t)
        if len(mms) == 1:
            f.thickness = mms.pop()
        elif len(mms) > 1:
            f.thickness_conflict = True
        words = re.findall(r"[a-z]+|\d+(?:\.\d+)?", t)
        prev_was_code = False
        cats: Set[str] = set()
        for w in words:
            if re.fullmatch(r"\d+(?:\.\d+)?", w):
                is_code = w in self.store.code_numbers and w != "710"
                if w == "710":
                    cats.add(PLY)
                    prev_was_code = False
                elif is_code:
                    if f.code_num and f.code_num != w:
                        f.multi_codes = True
                    f.code_num = f.code_num or w
                    prev_was_code = True
                elif re.fullmatch(r"[4-6]\d{3}", w) and not f.code_num:
                    f.unknown_code = w
                    prev_was_code = True
                else:
                    prev_was_code = False
                continue
            w = HINDI_COLOURS.get(w, w)
            w = canon(w)
            if w in PREFIX_CATEGORY and w not in CATEGORY_WORDS:
                cats.add(PREFIX_CATEGORY[w])
            elif w in CATEGORY_WORDS and w not in ("atm",):
                cats.add(CATEGORY_WORDS[w])
            elif w == "atm":
                cats.add(ASA)
            elif w == "dl":
                cats.add(LAMINATE)
            elif w in FINISH_WORDS:
                f.finishes.add(FINISH_WORDS[w])
            elif w in ALWAYS_SUFFIX or (w in ONLY_AFTER_NUMBER_SUFFIX and prev_was_code):
                f.suffixes.add(w)
            elif w in self.colour_vocab:
                f.tokens.add(w)
            elif len(w) >= 5:
                close = difflib.get_close_matches(w, self.fuzzy_vocab, n=2, cutoff=FUZZY_CUTOFF)
                if len(close) == 1 or (len(close) == 2 and
                        difflib.SequenceMatcher(None, w, close[0]).ratio()
                        - difflib.SequenceMatcher(None, w, close[1]).ratio() > 0.08):
                    fixed = close[0]
                    f.notes.append(f"typo '{w}' read as '{fixed}'")
                    if fixed in FINISH_WORDS:
                        f.finishes.add(FINISH_WORDS[fixed])
                    elif fixed in CATEGORY_WORDS:
                        cats.add(CATEGORY_WORDS[fixed])
                    else:
                        f.tokens.add(canon(fixed))
            prev_was_code = False
        if len(cats) == 1:
            f.category = next(iter(cats))
        elif len(cats) > 1:
            f.category_conflict = True
        return f

    # ------------------------------------------------------------------
    def _scope(self, f: Features, unit: Optional[str]) -> List[Item]:
        items = list(self.store.items.values())
        if f.category:
            return [i for i in items if i.category == f.category]
        edge_signal = unit in ("metre", "roll") or (f.thickness in (22.0, 45.0))
        if edge_signal:
            return [i for i in items if i.category == EDGE]
        pool = [i for i in items if i.category != EDGE]
        # a bare finish word ("gloss 10") can only mean a laminate
        if f.finishes and not (f.code_num or f.tokens):
            pool = [i for i in pool if i.category == LAMINATE]
        return pool

    @staticmethod
    def _thickness_ok(i: Item, v: float) -> bool:
        if i.category == EDGE:
            return (i.width is not None and float(i.width) == v) or i.thickness == v
        return i.thickness == v

    def _filter(self, pool: List[Item], f: Features, drop: Set[str]) -> List[Item]:
        out = []
        for i in pool:
            if "code" not in drop and f.code_num and i.number != f.code_num:
                continue
            if "suffix" not in drop and f.suffixes and i.suffix not in f.suffixes:
                continue
            if "finish" not in drop and f.finishes and i.category == LAMINATE and i.suffix not in f.finishes:
                continue
            if "tokens" not in drop and f.tokens and not f.tokens <= i.tokens:
                continue
            if "thickness" not in drop and f.thickness is not None and not self._thickness_ok(i, f.thickness):
                continue
            out.append(i)
        return out

    def match(self, text: str, unit: Optional[str] = None) -> MatchResult:
        f = self.features(text)
        notes = list(f.notes)
        if f.category_conflict:
            return MatchResult("ambiguous", reason="two different product types were mentioned", notes=notes)
        if f.thickness_conflict:
            return MatchResult("ambiguous", reason="more than one thickness was mentioned", notes=notes)
        if f.multi_codes:
            return MatchResult("ambiguous", reason="more than one product code in one line", notes=notes)
        if not f.has_signal:
            return MatchResult("empty", reason="no product identified", notes=notes)
        if f.unknown_code and not f.code_num:
            return MatchResult("not_found", reason=f"code {f.unknown_code} is not in the catalogue", notes=notes)
        # a word / colour that we do not stock must never fall back to a guess
        pool = self._scope(f, unit)
        cands = self._filter(pool, f, drop=set())
        if not cands:
            return MatchResult("not_found", candidates=self._suggest(pool, f),
                               reason="no catalogue item fits all the details given", notes=notes)
        # same design, different thickness (e.g. DL 4170 SF 0.8mm vs 1mm): ask unless thickness given
        if len(cands) == 1 and f.thickness is None:
            sib = [i for i in self.store.items.values()
                   if i.number == cands[0].number and i.suffix == cands[0].suffix
                   and i.category == cands[0].category and i.code != cands[0].code
                   and i.width == cands[0].width and i.category not in (PLY, EDGE)]
            if sib:
                return MatchResult("ambiguous", candidates=sorted(sib + cands, key=lambda x: x.code),
                                   reason="same design in different thickness", notes=notes)
        if len(cands) == 1:
            return MatchResult("unique", item=cands[0], candidates=cands, notes=notes)
        return MatchResult("ambiguous", candidates=sorted(cands, key=lambda x: x.code),
                           reason="more than one product fits", notes=notes)

    def _suggest(self, pool: List[Item], f: Features) -> List[Item]:
        """Closest real products, shown to the dealer as options (never auto-selected)."""
        for drop in ({"thickness"}, {"finish", "suffix"}, {"thickness", "finish", "suffix"},
                     {"tokens", "thickness", "finish", "suffix"}):
            c = self._filter(pool, f, drop=drop)
            if c and (f.code_num or f.tokens or f.category or "tokens" not in drop):
                return sorted(c, key=lambda x: x.code)[:6]
        return []
