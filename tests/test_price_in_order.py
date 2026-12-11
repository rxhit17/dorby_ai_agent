"""An order that ALSO asks the price gets the catalogue rate in the reply.

The price question never changes the intent or the status, and a dealer-quoted
price is still a negotiation (needs_human), not a price question.
"""
import pytest


@pytest.mark.parametrize("number,text,expected_bits", [
    ("+919800000001", "DL 4110 HG i wanted this sheet 45 and how much it cost ?",
     ["Rs.1,550 per sheet", "45 sheets = Rs.69,750", "31 available = Rs.48,050"]),
    ("+919800000011", "4130 HG 10 sheet chahiye, rate bhi batao",
     ["Dorby price list ke hisab se rate", "Rs.1,450 per sheet", "10 sheets = Rs.14,500"]),
    ("+919800000006", "4120 zero stone 20\nedge band 4101 22mm 200 mtr\n4125 oak 10\ntotal kitna hoga",
     ["Rs.18 per metre, 200 m = Rs.3,600", "20 sheets = Rs.29,000", "8 available = Rs.9,200"]),
])
def test_short_stock_reply_includes_catalogue_rate(agent, auditor, number, text, expected_bits):
    r = agent.process("P", number, text)
    assert r["status"] == "short_stock" and r["intent"] == "order"
    assert "price_asked" in r["flags"]
    for bit in expected_bits:
        assert bit in r["reply_to_dealer"], r["reply_to_dealer"]
    assert auditor.check(r) == []


def test_no_rates_added_when_price_not_asked(agent):
    r = agent.process("P", "+919800000001", "DL 4110 HG 45 sheets")
    assert r["status"] == "short_stock"
    assert "price_asked" not in r["flags"] and "price list" not in r["reply_to_dealer"]


def test_how_much_stock_is_not_a_price_question(agent):
    r = agent.process("P", "+919800000001", "DL 4110 HG 45 sheets, how much stock available?")
    assert "price_asked" not in r["flags"]


def test_dealer_quoted_rate_is_still_negotiation(agent):
    r = agent.process("P", "+919800000001", "4107 SF 45 sheets bhejo rate 1000 lagao")
    assert r["status"] == "needs_human" and "price_asked" not in r["flags"]
    assert "1000" not in r["reply_to_dealer"] and "Rs.1,000" not in r["reply_to_dealer"]


def test_on_hold_dealer_gets_no_prices(agent):
    r = agent.process("P", "+919800000003", "4115 teak 30 pcs need, price?")
    assert r["status"] == "on_hold" and "Rs." not in r["reply_to_dealer"]


def test_ready_reply_already_has_rate_and_total(agent):
    r = agent.process("P", "+919800000001", "DL 4101 SF 20 sheet bhej do, kitne ka padega?")
    assert r["status"] == "ready"
    assert "Rs.1,150/sheet" in r["reply_to_dealer"] and "Total Rs.23,000" in r["reply_to_dealer"]
