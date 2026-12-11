"""Exhaustive check: every dealer-depot x every catalogue item x several ways of writing it x several
quantities, judged by an INDEPENDENT oracle that reads the raw CSV (no code shared with the agent)."""
import csv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def rows(name):
    with open(ROOT / "data" / name, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


CAT = {r["item_code"].strip(): r for r in rows("catalogue.csv")}
STOCK = rows("stock.csv")
DEALER_FOR_DEPOT = {"Bhiwandi": "+919800000001", "Ahmedabad": "+919800000004", "Delhi": "+919800000006"}


def free(code, depot):
    return sum(max(int(r["on_hand"]) - int(r["reserved"]), 0)
               for r in STOCK if r["item_code"] == code and r["depot"] == depot and r["grade"] == "A")


def variants(code, qty):
    """Several ways a dealer might write the same line."""
    item = CAT[code]
    out = []
    if item["unit"] == "metre":
        num, width = code.split()[1].split("-")
        out += [f"{code} {qty} mtr", f"edge band {num} {width}mm {qty} metres", f"{code.lower()} {qty} m"]
    elif code.startswith("PLY"):
        thk = code.split("-")[1]
        out += [f"{code} {qty} sheets", f"plywood {thk}mm {qty} sheets", f"{qty} nos ply {thk}mm"]
    else:
        out += [f"{code} {qty} sheets", f"{code.lower().replace(' ', '')} {qty}", f"{qty} nos {code}", f"{code} x{qty}"]
    return out


def expected(code, depot, qty):
    item = CAT[code]
    if item["status"].strip().lower() != "active":
        return "needs_clarification", []
    if code == "DL 4170 SF":                 # same design in 0.8 mm and 1 mm: must ask unless thickness is written
        return "needs_clarification", []
    return ("ready" if qty <= free(code, depot) else "short_stock"), [(code, qty)]


CASES = []
for depot, number in DEALER_FOR_DEPOT.items():
    for code in CAT:
        f = free(code, depot)
        for qty in sorted({1, 7, f, f + 1} - {0}):
            for text in variants(code, qty):
                CASES.append((number, depot, code, qty, text))


def test_case_count_is_large():
    assert len(CASES) > 1500


def test_every_item_every_depot_every_format(agent, auditor):
    failures = []
    for number, depot, code, qty, text in CASES:
        r = agent.process("P", number, text)
        status, lines = expected(code, depot, qty)
        got = [(l["item_code"], l["qty"]) for l in r["lines"]]
        if code == "DL 4170 SF" and "x" in text and False:
            pass
        if r["status"] != status or got != lines or auditor.check(r):
            failures.append((text, depot, r["status"], got, status, lines))
    assert not failures, f"{len(failures)} of {len(CASES)} failed; first: {failures[:5]}"


def test_edge_band_rolls_convert_at_50_m(agent):
    r = agent.process("R", "+919800000006", "edge band 4101 22mm 4 roll")
    assert r["lines"][0]["qty"] == 200 and r["lines"][0]["item_code"] == "EB 4101-22"
