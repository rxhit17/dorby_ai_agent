"""Compare an agent result with an expected answer (used by evaluate.py and pytest)."""

from __future__ import annotations

from typing import Dict, List


def _lines_map(lines: List[Dict]) -> Dict[str, object]:
    return {l["item_code"]: l.get("qty") for l in (lines or [])}


def compare(expected: Dict, result: Dict) -> Dict:
    details: List[str] = []
    ok_dealer = result.get("dealer_id") == expected.get("dealer_id")
    ok_intent = result.get("intent") == expected.get("intent")
    ok_status = result.get("status") == expected.get("status")
    if not ok_dealer:
        details.append(f"dealer {result.get('dealer_id')} != {expected.get('dealer_id')}")
    if not ok_intent:
        details.append(f"intent {result.get('intent')} != {expected.get('intent')}")
    if not ok_status:
        details.append(f"status {result.get('status')} != {expected.get('status')}")

    exp, got = expected.get("lines", []), result.get("lines", [])
    em, gm = _lines_map(exp), _lines_map(got)
    ok_lines = set(em) == set(gm) and all(em[c] is None or float(em[c]) == float(gm[c]) for c in em if c in gm)
    if not ok_lines:
        details.append(f"lines {sorted(gm.items(), key=str)} != {sorted(em.items(), key=str)}")

    ok_numbers = True
    gl = {l["item_code"]: l for l in got}
    for e in exp:
        g = gl.get(e["item_code"])
        if g is None:
            continue
        for k in ("rate_inr", "free_stock", "stock_ok"):
            if k in e and g.get(k) != e[k]:
                ok_numbers = False
                details.append(f"{e['item_code']}.{k}: {g.get(k)} != {e[k]}")
    return {"dealer": ok_dealer, "intent": ok_intent, "status": ok_status, "lines": ok_lines,
            "numbers": ok_numbers, "all": all([ok_dealer, ok_intent, ok_status, ok_lines, ok_numbers]),
            "details": details}
