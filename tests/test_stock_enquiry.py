"""Stock questions.

* product + quantity + "available?" / "how much?"  -> an ORDER (stock and price checked by code)
* product, no quantity ("Is 4101 SF available?")   -> not_an_order: available / out of stock at
  the dealer's OWN depot + catalogue rate per sheet or metre. Nothing is ordered.
* no product ("stock hai?") or a dealer-quoted price -> a person (needs_human)
"""
import re

import pytest


@pytest.mark.parametrize("number,text,expected_bits", [
    ("+919800000001", "Is 4101 SF available?", ["DL 4101 SF", "available", "Rs.1,150 per sheet"]),
    ("+919800000001", "DL 4101 SF stock hai kya", ["available hai", "Rs.1,150 per sheet"]),
    ("+919800000004", "edge band 4101 22mm milega?", ["EB 4101-22", "abhi stock mein nahi hai", "Rs.18 per metre"]),
    ("+919800000001", "4101 ka stock hai?", ["DL 4101 SF", "DL 4101 HG", "Rs.1,450 per sheet"]),
])
def test_stock_enquiry_answers_availability_and_rate(agent, auditor, number, text, expected_bits):
    r = agent.process("S", number, text)
    assert (r["intent"], r["status"]) == ("other", "not_an_order")
    assert all(l["qty"] is None for l in r["lines"])          # nothing is ordered
    for bit in expected_bits:
        assert bit in r["reply_to_dealer"], r["reply_to_dealer"]
    assert auditor.check(r) == []


def test_out_of_stock_at_own_depot_never_offers_other_depot(agent):
    # DL 4130 HG: 0 free at Bhiwandi (D011's depot) but 25 at Ahmedabad and 75 at Delhi
    r = agent.process("S", "+919800000011", "4130 HG available?")
    assert r["status"] == "not_an_order" and r["lines"][0]["free_stock"] == 0
    reply = r["reply_to_dealer"]
    assert "out of stock" in reply
    for leak in ("Ahmedabad", "Delhi"):
        assert leak not in reply
    assert not re.search(r"(?<![\d,])(25|75)(?!\d)", reply)


def test_reply_does_not_give_stock_numbers(agent):
    r = agent.process("S", "+919800000001", "Is 4101 SF available?")
    assert r["lines"][0]["free_stock"] == 150                 # staff see the number ...
    assert not re.search(r"(?<![\d,])150(?!\d)", r["reply_to_dealer"])   # ... the dealer gets yes/no


def test_order_lines_with_questions_are_an_order(agent, auditor):
    text = "4120 zero stone 20\nedge band 4101 22mm 200 mtr\n4125 oak 10 is this available and  how much all this cost me ?"
    r = agent.process("S", "+919800000006", text)
    assert (r["intent"], r["status"]) == ("order", "short_stock")
    assert {"availability_asked", "price_asked"} <= set(r["flags"])
    assert "only 8 available" in r["reply_to_dealer"] and "Rs.11,500" in r["reply_to_dealer"]
    assert auditor.check(r) == []


def test_ready_order_that_asked_availability_says_yes(agent):
    r = agent.process("S", "+919800000004", "4130 HG available hai? 10 sheet")
    assert r["status"] == "ready" and "sab items available hain" in r["reply_to_dealer"]


def test_one_sheet_rate_is_price_question_not_order(agent):
    r = agent.process("S", "+919800000001", "1 sheet ka rate kya hai 4101 SF")
    assert (r["intent"], r["status"]) == ("price_enquiry", "not_an_order")


@pytest.mark.parametrize("text", ["stock hai?", "stock kab aayega",
                                  "DL 4101 SF 10 sheets available? rate 900 chalega",
                                  "4101 SF available? 10% discount milega?"])
def test_unreadable_or_negotiation_goes_to_person(agent, text):
    assert agent.process("S", "+919800000001", text)["status"] == "needs_human"


def test_discontinued_enquiry_is_never_available(agent):
    r = agent.process("S", "+919800000001", "4102 HG available?")
    assert r["status"] == "needs_clarification" and r["lines"] == []
    assert "discontinued" in r["reply_to_dealer"]
