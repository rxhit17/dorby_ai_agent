"""The 20 given messages and the 73 extra cases, against the hand-written answer key."""
import json
from pathlib import Path

import pytest

from order_agent.scoring import compare

ROOT = Path(__file__).resolve().parent.parent
MAIN = json.loads((ROOT / "data" / "test_messages.json").read_text(encoding="utf-8"))
EXTRA = json.loads((ROOT / "extra_messages.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "expected_answers.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("m", MAIN, ids=[m["id"] for m in MAIN])
def test_given_messages(agent, auditor, m):
    r = agent.process(m["id"], m["from_number"], m["text"])
    c = compare(EXPECTED[m["id"]], r)
    assert c["all"], c["details"]
    assert auditor.check(r) == []


@pytest.mark.parametrize("m", EXTRA, ids=[m["id"] for m in EXTRA])
def test_extra_messages(agent, auditor, m):
    r = agent.process(m["id"], m["from_number"], m["text"])
    c = compare(m["expected"], r)
    assert c["all"], (m["text"], c["details"])
    assert auditor.check(r) == []


def test_results_have_required_shape(agent):
    r = agent.process("M03", "+919800000004", "4130 gloss 15 nos urgent")
    for k in ("message_id", "dealer_id", "intent", "status", "lines", "reply_to_dealer", "notes_for_staff"):
        assert k in r
    ln = r["lines"][0]
    for k in ("item_code", "qty", "unit", "rate_inr", "depot", "free_stock", "stock_ok"):
        assert k in ln
    assert (ln["item_code"], ln["qty"], ln["rate_inr"], ln["depot"], ln["free_stock"], ln["stock_ok"]) == \
        ("DL 4130 HG", 15, 1450, "Ahmedabad", 25, True)


def test_reply_language_follows_dealer(agent):
    en = agent.process("a", "+919800000001", "Need 10 sheets 4101 SF")
    hi = agent.process("b", "+919800000001", "Bhai 4101 SF 10 sheet bhej do")
    assert en["language"] == "english" and en["reply_to_dealer"].startswith("Hello")
    assert hi["language"] == "hinglish" and hi["reply_to_dealer"].startswith("Namaste")
