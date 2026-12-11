"""Question -> plan.  The plan only names a WHITELISTED query function + parameters.
The numbers are produced by SQL in engine.py, never by a language model.

RuleRouter answers the standard questions (the assessment questions, net sales by
category/dealer/state/month, top dealers, lapsed dealers, margin) with no API key.
With `strict=True` (an LLM is available) it only answers questions it fully covers;
anything more specific is left to the guarded Text-to-SQL in text_to_sql.py.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .engine import CATEGORIES, SalesDB, current_fy_start, fy_label, fy_range

FUNCTIONS = {"net_sales_by_category", "top_dealers", "dealers_not_bought_since", "margin", "net_sales_by"}
GROUP_BYS = {"dealer", "item", "state", "month", "category"}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], 1)}
MONTHS.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
               "oct": 10, "nov": 11, "dec": 12})
# Words a standard query FULLY understands.  In strict mode (an LLM is available) a standard query
# answers only if every word of the question is known; any other word ("top 5 state", "bought",
# "most", a city ...) means the question asks something else, so the LLM writes the SQL instead.
BASE_WORDS = set("""net sales sale sold selling value values revenue turnover amount amounts quantity quantities qty
total totals by category categories categorywise wise for in of the a an what whats is are was were our we
show me give tell please pls how much during from to till until between and on since after fy financial year
calendar this current last previous rs inr rupees get see check all overall data period""".split())
GROUP_WORDS = set("""dealer dealers state states month months monthly item items product products sku skus each per
breakdown split""".split())
TOP_WORDS = set("""top best biggest largest leading highest dealers dealer customers customer buyers parties which
most""".split())
PERIOD_WORDS = set("""january february march april may june july august september october november december jan feb mar
apr jun jul aug sep sept oct nov dec st nd rd th q""".split())
NAME_WORDS = {"laminate", "laminates", "acrylic", "acro", "asa", "acrotech", "edge", "band", "banding", "plywood",
              "ply", "metre", "metres", "sheet", "sheets"}
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10}
CATEGORY_WORDS = {
    "laminate": "Laminate", "laminates": "Laminate", "acrylic": "Acrylic ACRO+", "acro": "Acrylic ACRO+",
    "asa": "ASA Acrotech", "acrotech": "ASA Acrotech", "edge": "Edge Banding", "banding": "Edge Banding",
    "plywood": "Plywood", "ply": "Plywood",
}


@dataclass
class Plan:
    fn: str
    params: Dict[str, Any] = field(default_factory=dict)
    why: str = ""
    period_label: str = ""
    notes: List[str] = field(default_factory=list)
    clarify: Optional[str] = None      # set when the question cannot be run as asked


# ---------------------------------------------------------------- dates
def _yr(s: str) -> int:
    return int(s)


def _month_end(y: int, m: int) -> date:
    return (date(y + (m == 12), (m % 12) + 1, 1) - timedelta(days=1))


def _valid(y: int, m: int, d: int) -> Optional[str]:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None          # e.g. 31-02-2026: not a date, never guessed


# something that looks like a date: if we cannot read it we must not silently ignore it
DATE_LIKE_RE = re.compile(r"\b\d{1,2}\s*[/.\-]\s*\d{1,2}\s*[/.\-]\s*\d{2,4}\b|\b20\d{2}-\d{1,2}-\d{1,2}\b|"
                          r"\b\d{1,2}(st|nd|rd|th)?\s+(of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b")


def parse_dates(text: str) -> List[str]:
    """All dates in the text, in order (used for 'from X to Y' / 'between X and Y')."""
    found, t = [], text.lower()
    for piece in re.split(r"\b(?:to|till|until|and|upto|up\s+to|through)\b|–", t):
        d = parse_date(piece)
        if d:
            found.append(d)
    return found


def parse_date(text: str) -> Optional[str]:
    t = text.lower()
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        return _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(20\d{2})\b", t)   # dd/mm/yyyy, dd-mm-yyyy (India)
    if m:
        return _valid(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})\.?,?\s+(20\d{2})\b", t)
    if m and m.group(2) in MONTHS:
        return _valid(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b", t)
    if m and m.group(1) in MONTHS:
        return _valid(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    return None


def parse_period(q: str, db: SalesDB, today: Optional[date] = None) -> Tuple[str, str, str, List[str]]:
    """-> (start, end, label, notes). Defaults to all data if no period is mentioned."""
    t = q.lower()
    today = today or date.today()
    notes: List[str] = []
    m = re.search(r"(?:\bfy|f\.y\.|financial\s+year)\s*'?(\d{4}|\d{2})\s*(?:-|/|–|to)\s*'?(\d{4}|\d{2})\b", t) \
        or re.search(r"\b(20\d{2})\s*(?:-|/|–)\s*(\d{2}|20\d{2})\b", t)
    if m:
        a = _yr(m.group(1))
        a = a + 2000 if a < 100 else a
        s, e = fy_range(a)
        qm = re.search(r"\bq([1-4])\b", t)
        if qm:
            k = int(qm.group(1))
            sm = [(4, 6), (7, 9), (10, 12), (1, 3)][k - 1]
            y1 = a if sm[0] >= 4 else a + 1
            s, e = f"{y1}-{sm[0]:02d}-01", _month_end(y1, sm[1]).isoformat()
            return s, e, f"Q{k} {fy_label(a)}", notes
        return s, e, fy_label(a), notes
    if re.search(r"\b(this|current)\s+(fy|financial\s+year)\b", t):
        a = current_fy_start(today)
        s, e = fy_range(a)
        return s, e, fy_label(a) + " (to date)", notes
    if re.search(r"\b(last|previous)\s+(fy|financial\s+year)\b", t):
        a = current_fy_start(today) - 1
        s, e = fy_range(a)
        return s, e, fy_label(a), notes
    m = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
                  r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?\s*,?\s*(20\d{2})\b", t)
    if m and not re.search(r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + m.group(1), t):
        mo, y = MONTHS[m.group(1)], int(m.group(2))
        return f"{y}-{mo:02d}-01", _month_end(y, mo).isoformat(), f"{m.group(1).title()} {y}", notes
    m = re.search(r"\b(?:in|for|during|of|year|calendar\s+year)\s+(20\d{2})\b(?!\s*[-/–]\s*\d)", t)
    if m:                                   # "in 2026" = calendar year (FY needs "FY"/"financial year")
        y = int(m.group(1))
        return f"{y}-01-01", f"{y}-12-31", f"calendar year {y}", notes
    ds = parse_dates(t)
    if len(ds) >= 2 and re.search(r"\b(from|between|to|till|until)\b", t):
        a, b = sorted(ds[:2])
        return a, b, f"{a} to {b}", notes
    d1 = parse_date(t)
    if d1 and re.search(r"\b(since|from|after|on or after|starting)\b", t):
        return d1, db.data_to, f"{d1} to {db.data_to}", notes
    notes.append(f"No period given - used all data ({db.data_from} to {db.data_to}).")
    return db.data_from, db.data_to, f"all data ({db.data_from} to {db.data_to})", notes


# ------------------------------------------------------------ rule router
class RuleRouter:
    def __init__(self, db: SalesDB):
        self.db = db
        self.states = {r["state"].lower(): r["state"] for r in db.dealers.values()}
        self._known = None

    def _known_words(self) -> set:
        words = set(BASE_WORDS) | PERIOD_WORDS | NAME_WORDS
        for r in self.db.dealers.values():
            words |= set(re.findall(r"[a-z]+", (r["dealer_name"] + " " + r["state"]).lower()))
        return words

    def fully_understood(self, t: str, extra: set) -> bool:
        """True if every word of the question is one the chosen standard query handles."""
        if self._known is None:
            self._known = self._known_words()
        t = re.sub(r"\bd\d{3}\b|acro\+|[\d]+", " ", t)                      # dealer ids, numbers, dates
        unknown = [w for w in re.findall(r"[a-z]+", t) if w not in (self._known | extra)]
        return not unknown

    def _category(self, t: str) -> Optional[str]:
        if re.search(r"\bedge\s*-?\s*band", t):
            return "Edge Banding"
        for w, c in CATEGORY_WORDS.items():
            if re.search(rf"\b{w}\b", t):
                return c
        return None

    def _dealer(self, q: str) -> Optional[str]:
        m = re.search(r"\bD\d{3}\b", q, re.I)
        if m and m.group(0).upper() in self.db.dealers:
            return m.group(0).upper()
        for did, r in self.db.dealers.items():
            if r["dealer_name"].lower() in q.lower():
                return did
        return None

    def route(self, q: str, today: Optional[date] = None, strict: bool = False,
              period: Optional[Tuple[str, str]] = None) -> Optional[Plan]:
        """strict=True: only questions the standard queries fully answer (an LLM handles the rest).
        period=(start, end) from the calendar: it always wins over dates written in the question."""
        t = q.lower()
        if period:
            s, e = period
            label, notes = f"{s} to {e} (calendar)", ["Period chosen in the calendar; dates in the question text are ignored."]
        else:
            s, e, label, notes = parse_period(q, self.db, today)
            if label.startswith("all data") and DATE_LIKE_RE.search(t):
                return Plan("net_sales_by_category", {}, "unreadable date", label, [],
                            clarify="I could not read the date(s) in your question, so nothing was run. "
                                    "Please pick the period in the calendar, or write dates like 01-07-2025.")
        cat, dealer = self._category(t), self._dealer(q)
        state = next((v for k, v in self.states.items() if re.search(rf"\b{k}\b", t)), None)

        if re.search(r"\b(profit|margin|margins|gross\s+margin|markup|cost\s+price)\b", t):
            return Plan("margin", {"category": cat, "start": s, "end": e}, "margin question", label, notes)

        if re.search(r"(not|n't|never|no)\s+(bought|purchased|ordered|purchase|order)\b|stopped\s+buying|"
                     r"\b(lapsed|dormant|inactive\s+dealers?)\b|no\s+(orders?|purchases?)\s+(since|after|from|on)", t):
            d = parse_date(t) if not period else (parse_date(t) or period[0])
            if not d:
                return Plan("dealers_not_bought_since", {}, "inactive dealers", label, notes,
                            clarify="Please give the date (e.g. 'since 1 September 2026').")
            return Plan("dealers_not_bought_since", {"since": d}, "dealers with no invoice since a date", f"since {d}", [])

        if re.search(r"\b(top|best|biggest|largest|leading|highest)\b.*\b(dealers?|customers?|buyers?|parties)\b", t) \
                or re.search(r"\bwhich\s+dealers?\b.*\b(most|highest|biggest)\b", t):
            n = 5
            m = re.search(r"\btop\s*(\d+)\b", t)
            if m:
                n = int(m.group(1))
            else:
                m = re.search(r"\btop\s+(" + "|".join(NUM_WORDS) + r")\b", t)
                if m:
                    n = NUM_WORDS[m.group(1)]
            n = max(1, min(n, 50))
            if strict and (state or dealer or re.search(r"\b(least|lowest|worst|bottom|month|items?|products?|"
                                                        r"metres?|meters?|mtrs?|sheets?|qty|quantity|quantities|"
                                                        r"volume|units?)\b", t)):
                return None          # top_dealers cannot filter by state / dealer or rank the other way
            if strict and not self.fully_understood(t, TOP_WORDS | set(NUM_WORDS)):
                return None
            return Plan("top_dealers", {"start": s, "end": e, "n": n, "category": cat}, "top dealers by net value", label, notes)

        gb = None
        for pat, g in ((r"\b(by|per|each|wise)\s+dealer|dealer[- ]wise", "dealer"),
                       (r"\b(by|per|each)\s+state|state[- ]wise", "state"),
                       (r"\b(by|per|each)\s+month|monthly|month[- ]wise|month\s+on\s+month", "month"),
                       (r"\b(by|per|each)\s+(item|product|sku)|item[- ]wise|best\s+selling|top\s+(items?|products?)", "item")):
            if re.search(pat, t):
                gb = g
                break
        if strict and not self.fully_understood(t, GROUP_WORDS if gb else set()):
            return None
        if gb:
            return Plan("net_sales_by", {"group_by": gb, "start": s, "end": e, "category": cat,
                                         "dealer_id": dealer, "state": state}, f"net sales by {gb}", label, notes)
        if re.search(r"\b(sales|sold|revenue|turnover|sale|value|quantity|qty)\b", t):
            return Plan("net_sales_by_category", {"start": s, "end": e, "category": cat, "dealer_id": dealer,
                                                  "state": state}, "net sales by category", label, notes)
        return None
