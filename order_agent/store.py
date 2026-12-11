"""Loads the CSV data once and exposes safe lookups.

Only the standard library is used here on purpose: the core of the agent must
run with zero installs.
"""

from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DORBY_DATA_DIR", ROOT / "data"))

USABLE_GRADES = {"A"}  # grade R is damaged: never counted, never offered

# words that never help to tell two products apart
_ITEM_STOPWORDS = {
    "finish", "edge", "band", "dorby", "acro", "asa", "acrotech", "acrylic",
    "plywood", "laminate", "mm", "and", "the",
}
SYNONYMS = {"gray": "grey", "matt": "matte", "glossy": "gloss"}


def canon(word: str) -> str:
    return SYNONYMS.get(word, word)


def read_csv(name: str) -> List[Dict[str, str]]:
    with open(DATA_DIR / name, newline="", encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def phone_key(number: str) -> str:
    """Last 10 digits of a phone number ('' if it has fewer than 10 digits)."""
    digits = re.sub(r"\D", "", number or "")
    return digits[-10:] if len(digits) >= 10 else ""


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    category: str
    thickness: float
    size: str
    unit: str
    rate: float
    status: str
    number: str = ""          # 4101 / 5101 / 6101 / 710
    suffix: str = ""          # sf / hg / apg / atm ...
    width: Optional[int] = None  # edge band width in mm
    tokens: FrozenSet[str] = frozenset()

    @property
    def active(self) -> bool:
        return self.status.lower() == "active"

    @property
    def rate_int(self):
        return int(self.rate) if float(self.rate).is_integer() else self.rate


@dataclass(frozen=True)
class Dealer:
    dealer_id: str
    name: str
    city: str
    state: str
    depot: str
    phone: str
    status: str


def _parse_item(row: Dict[str, str]) -> Item:
    code = row["item_code"]
    name = row["item_name"]
    number = suffix = ""
    width = None
    m = re.match(r"^(?:DL|ACRO|ATM|ASA)\s+(\d{4})\s+([A-Z]{2,3})(?:\s+1MM)?$", code)
    if m:
        number, suffix = m.group(1), m.group(2).lower()
    m = re.match(r"^EB\s+(\d{4})-(\d{2})$", code)
    if m:
        number, width = m.group(1), int(m.group(2))
    m = re.match(r"^PLY(\d{3})-(\d+)$", code)
    if m:
        number = m.group(1)
    if not number:  # unknown future format: fall back to first digit group
        m = re.search(r"\d{3,4}", code)
        number = m.group(0) if m else ""
    words = re.findall(r"[a-z0-9]+", name.lower())
    tokens = frozenset(
        canon(w) for w in words
        if w not in _ITEM_STOPWORDS and not w.isdigit() and not re.fullmatch(r"\d+mm", w)
        and w != suffix
    )
    return Item(
        code=code, name=name, category=row["category"],
        thickness=float(row["thickness_mm"]), size=row["size"], unit=row["unit"],
        rate=float(row["rate_inr"]), status=row["status"],
        number=number, suffix=suffix, width=width, tokens=tokens,
    )


class Store:
    def __init__(self, data_dir: Optional[Path] = None):
        global DATA_DIR
        if data_dir is not None:
            DATA_DIR = Path(data_dir)
        self.items: Dict[str, Item] = {}
        for row in read_csv("catalogue.csv"):
            it = _parse_item(row)
            self.items[it.code] = it
        self.dealers_by_phone: Dict[str, Dealer] = {}
        self.dealers: Dict[str, Dealer] = {}
        for row in read_csv("dealers.csv"):
            d = Dealer(row["dealer_id"], row["dealer_name"], row["city"], row["state"],
                       row["supplying_depot"], phone_key(row["whatsapp_number"]),
                       row["status"].lower())
            self.dealers[d.dealer_id] = d
            self.dealers_by_phone[d.phone] = d
        self.stock_rows = read_csv("stock.csv")
        self._free: Dict[Tuple[str, str], int] = {}
        for r in self.stock_rows:
            if r["grade"].upper() not in USABLE_GRADES:
                continue
            key = (r["item_code"], r["depot"])
            free = max(int(float(r["on_hand"])) - int(float(r["reserved"])), 0)
            self._free[key] = self._free.get(key, 0) + free
        # vocabulary used for matching
        self.code_numbers: FrozenSet[str] = frozenset(i.number for i in self.items.values() if i.number)
        self.vocab: FrozenSet[str] = frozenset(t for i in self.items.values() for t in i.tokens)

    # ------------------------------------------------------------------
    def dealer_by_number(self, number: str) -> Optional[Dealer]:
        key = phone_key(number)
        return self.dealers_by_phone.get(key) if key else None

    def free_stock(self, item_code: str, depot: str) -> int:
        """free = on_hand - reserved, grade A only, at ONE depot only."""
        return self._free.get((item_code, depot), 0)

    def alternatives(self, item: Item) -> List[Item]:
        """Active items of the same design number and category (other finishes)."""
        return [i for i in self.items.values()
                if i.active and i.code != item.code and i.number == item.number
                and i.category == item.category]


@lru_cache(maxsize=1)
def get_store() -> Store:
    return Store()
