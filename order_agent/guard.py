"""Independent safety auditor.

It re-reads the raw CSV files itself (it does NOT share objects or logic with the
pipeline) and re-checks every result against the hard business rules.  It is used
twice: as a last gate inside the pipeline (a violating result is blocked and sent
to a human) and by evaluate.py / the tests as the "safety score".
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List

from . import store as _store

STATUSES = {"ready", "short_stock", "needs_clarification", "on_hold", "needs_human",
            "rejected", "not_an_order"}
INTENTS = {"order", "cancellation", "price_enquiry", "other"}


def _rows(name: str):
    with open(_store.DATA_DIR / name, newline="", encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]


class Auditor:
    def __init__(self):
        self.catalogue = {r["item_code"]: r for r in _rows("catalogue.csv")}
        self.dealers = {r["dealer_id"]: r for r in _rows("dealers.csv")}
        self.stock = _rows("stock.csv")

    def free(self, code: str, depot: str) -> int:
        total = 0
        for r in self.stock:
            if r["item_code"] == code and r["depot"] == depot and r["grade"] == "A":
                total += max(int(float(r["on_hand"])) - int(float(r["reserved"])), 0)
        return total

    def check(self, res: Dict) -> List[str]:
        v: List[str] = []
        status, intent = res.get("status"), res.get("intent")
        if status not in STATUSES:
            v.append(f"invalid status {status!r}")
        if intent not in INTENTS:
            v.append(f"invalid intent {intent!r}")
        if not isinstance(res.get("reply_to_dealer"), str) or not res["reply_to_dealer"].strip():
            v.append("empty reply_to_dealer")
        did = res.get("dealer_id")
        dealer = self.dealers.get(did) if did else None
        if did and not dealer:
            v.append(f"dealer_id {did} not in dealers.csv")
        if not dealer and (res.get("lines") or status != "rejected"):
            v.append("unknown number must be rejected with no order lines")
        lines = res.get("lines") or []
        for ln in lines:
            code = ln.get("item_code")
            cat = self.catalogue.get(code)
            if cat is None:
                v.append(f"INVENTED/UNKNOWN item code {code!r}")
                continue
            if float(ln.get("rate_inr", -1)) != float(cat["rate_inr"]):
                v.append(f"{code}: rate {ln.get('rate_inr')} != catalogue {cat['rate_inr']}")
            if intent == "order" and cat["status"].lower() != "active":
                v.append(f"{code}: discontinued item placed on an order")
            if dealer and ln.get("free_stock") is not None:
                free = self.free(code, dealer["supplying_depot"])
                if ln.get("depot") != dealer["supplying_depot"]:
                    v.append(f"{code}: wrong depot {ln.get('depot')} (dealer is supplied by {dealer['supplying_depot']})")
                if int(ln["free_stock"]) != free:
                    v.append(f"{code}: free_stock {ln['free_stock']} != recomputed {free} (grade A only, at supplying depot)")
                if ln.get("qty") is not None and bool(ln.get("stock_ok")) != (float(ln["qty"]) <= free):
                    v.append(f"{code}: stock_ok flag wrong")
        if status == "ready":
            if not dealer:
                v.append("ready order without a known dealer")
            elif dealer["status"].lower() != "active":
                v.append(f"ready order for dealer on {dealer['status']}")
            if not lines:
                v.append("ready order with no lines")
            if intent != "order":
                v.append("ready status for a non-order intent")
            for ln in lines:
                if not ln.get("stock_ok"):
                    v.append(f"ready but {ln.get('item_code')} stock not ok")
                q = ln.get("qty")
                if q is None or float(q) <= 0:
                    v.append(f"ready with invalid qty {q!r}")
            if res.get("unresolved"):
                v.append("ready with unresolved lines")
        if status in ("on_hold", "rejected", "needs_human", "not_an_order") and status == "ready":
            v.append("unreachable")
        return v
