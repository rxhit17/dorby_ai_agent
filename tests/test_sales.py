"""Part B numbers re-computed by a second, independent method (plain Python over the CSV)."""
import csv
from collections import defaultdict
from pathlib import Path

import pytest

from sales_qa.ask import SalesAssistant
from sales_qa.engine import SalesDB, fy_range, inr
from sales_qa.router import RuleRouter

ROOT = Path(__file__).resolve().parent.parent
SALES = list(csv.DictReader(open(ROOT / "data" / "sales.csv", newline="", encoding="utf-8-sig")))
DEALERS = {r["dealer_id"] for r in csv.DictReader(open(ROOT / "data" / "dealers.csv", newline="", encoding="utf-8-sig"))}


@pytest.fixture(scope="module")
def bot():
    return SalesAssistant(SalesDB(), use_llm=False)


def real_sales(start, end):
    return [r for r in SALES if r["doc_type"] in ("invoice", "credit_note") and r["dealer_id"] in DEALERS
            and start <= r["doc_date"] <= end]


def test_q1_net_by_category_matches_independent_calc(bot):
    s, e = fy_range(2025)
    exp = defaultdict(lambda: [0.0, 0.0])
    for r in real_sales(s, e):
        exp[r["category"]][0] += float(r["qty"])
        exp[r["category"]][1] += float(r["amount_inr"])
    res = bot.ask("Net sales value and quantity by category for FY 2025-26.").results[0]
    got = {row[0]: (row[2], row[3]) for row in res.rows}
    assert set(got) == set(exp)
    for cat, (q, v) in exp.items():
        assert got[cat] == (q, v), cat
    assert exp["Edge Banding"] == [192540.0, 4635840.0]


def test_branch_transfers_and_depot_documents_are_not_sales(bot):
    s, e = fy_range(2025)
    naive = sum(float(r["amount_inr"]) for r in SALES if s <= r["doc_date"] <= e)
    ours = sum(row[3] for row in bot.ask("net sales by category FY 2025-26").results[0].rows)
    assert ours < naive and ours == sum(float(r["amount_inr"]) for r in real_sales(s, e))
    assert any(r["doc_type"] != "branch_transfer" and r["dealer_id"] not in DEALERS for r in SALES)   # the mislabelled CN


def test_credit_notes_are_subtracted_exactly_once(bot):
    s, e = fy_range(2025)
    res = bot.ask("Net sales by category for FY 2025-26").results[0]
    for cat, _, _, net, inv, cn in res.rows:
        assert abs(net - (inv + cn)) < 1e-6 and cn <= 0 and inv >= 0


def test_financial_year_boundaries(bot):
    assert fy_range(2025) == ("2025-04-01", "2026-03-31")
    a = bot.ask("Net sales by category for FY 2025-26").plan["period"]
    assert a == "FY 2025-26"
    inside = real_sales("2026-03-31", "2026-03-31") + real_sales("2025-04-01", "2025-04-01")
    assert inside                                     # boundary days exist in the data and are included
    assert bot.ask("net sales FY25-26").plan["period"] == "FY 2025-26"


def test_q2_top5_dealers_by_value(bot):
    s, e = fy_range(2025)
    tot = defaultdict(float)
    for r in real_sales(s, e):
        tot[r["dealer_id"]] += float(r["amount_inr"])
    exp = sorted(tot.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    a = bot.ask("Top 5 dealers by net sales value in FY 2025-26.")
    assert [(r[0], r[3]) for r in a.results[0].rows] == exp
    assert [r[0] for r in exp] == ["D011", "D002", "D005", "D007", "D006"]
    # per-category breakdown never adds sheets and metres together
    assert {r[2] for r in a.results[1].rows if r[1] == "Edge Banding"} == {"metre"}


def test_q3_dealers_not_bought_since(bot):
    a = bot.ask("Which dealers have not bought anything on or after 1 September 2026?")
    bought = {r["dealer_id"] for r in SALES if r["doc_type"] == "invoice" and r["doc_date"] >= "2026-09-01"}
    assert {r[0] for r in a.results[0].rows} == DEALERS - bought == {"D003", "D010", "D012"}


def test_q4_margin_is_refused_not_invented(bot):
    a = bot.ask("What is our profit margin on plywood?")
    assert a.answerable is False and "cost" in a.summary.lower()
    assert "%" not in a.summary


def test_every_answer_shows_the_sql_that_ran(bot):
    a = bot.ask("Top 3 dealers in FY 2025-26")
    assert all(r.shown_sql().upper().startswith("SELECT") for r in a.results)
    assert len(a.results[0].rows) == 3


def test_other_questions_and_filters(bot):
    a = bot.ask("net sales of plywood in October 2026")
    assert a.plan["fn"] == "net_sales_by_category" and a.plan["params"]["category"] == "Plywood"
    assert a.plan["params"]["start"] == "2026-10-01" and a.plan["params"]["end"] == "2026-10-31"
    exp = sum(float(r["amount_inr"]) for r in real_sales("2026-10-01", "2026-10-31") if r["category"] == "Plywood")
    assert a.results[0].rows[0][3] == exp
    b = bot.ask("monthly net sales")
    assert b.plan["fn"] == "net_sales_by"
    assert bot.ask("what is the weather").answerable is False


def test_indian_number_format():
    assert inr(12988400) == "1,29,88,400" and inr(-6400) == "-6,400" and inr(999) == "999"


def test_sql_injection_in_question_is_harmless(bot):
    a = bot.ask("net sales by category'; DROP TABLE sales; -- for FY 2025-26")
    assert a.answerable is False and a.results == []          # refused: the assistant only reads
    assert bot.db.con.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == len(SALES)


def test_calendar_year_in_question_is_used(bot):
    a = bot.ask("Monthly net sales of laminate in 2026")
    assert a.plan["params"]["start"] == "2026-01-01" and a.plan["params"]["end"] == "2026-12-31"
    assert all(r[0].startswith("2026-") for r in a.results[0].rows)


# ----------------------------------------------------------- calendar period + dates in text (2026-12-11)
def _net(start, end, cat=None):
    rows = [r for r in real_sales(start, end) if cat is None or r["category"] == cat]
    return sum(float(r["qty"]) for r in rows), sum(float(r["amount_inr"]) for r in rows)


def test_dd_mm_yyyy_range_in_text_is_used_not_all_data(bot):
    a = bot.ask("how much Acrylic ACRO+  qty is sale from 1 -07-2025 to 13-11-2026")
    assert a.plan["params"]["start"] == "2025-07-01" and a.plan["params"]["end"] == "2026-11-13"
    q, v = _net("2025-07-01", "2026-11-13", "Acrylic ACRO+")
    assert a.results[0].rows[0][2:4] == (q, v)


def test_calendar_wins_over_text_and_matches_independent_sum(bot):
    a = bot.ask("net sales of plywood in FY 2025-26", "2026-04-01", "2026-11-30")
    assert (a.plan["params"]["start"], a.plan["params"]["end"]) == ("2026-04-01", "2026-11-30")
    assert a.results[0].rows[0][2:4] == _net("2026-04-01", "2026-11-30", "Plywood")


def test_calendar_with_only_from_date(bot):
    a = bot.ask("net sales by category", "2026-10-01", None)
    assert a.plan["params"]["end"] == bot.db.data_to
    assert sum(r[3] for r in a.results[0].rows) == _net("2026-10-01", bot.db.data_to)[1]


def test_calendar_from_date_is_used_for_lapsed_dealers(bot):
    a = bot.ask("which dealers have not bought anything", "2026-09-01", None)
    assert {r[0] for r in a.results[0].rows} == {"D003", "D010", "D012"}


@pytest.mark.parametrize("start,end", [("2026-05-01", "2026-04-01"), ("2026-02-31", None), ("yesterday", None)])
def test_bad_calendar_dates_run_nothing(bot, start, end):
    a = bot.ask("net sales by category", start, end)
    assert a.answerable is False and a.results == []


@pytest.mark.parametrize("q", ["net sales of plywood on 31-02-2026", "net sales from 45-13-2025"])
def test_unreadable_date_is_not_silently_ignored(bot, q):
    a = bot.ask(q)
    assert a.answerable is False and a.results == [] and "calendar" in a.summary


def test_between_dates_with_slashes(bot):
    a = bot.ask("net sales between 01/07/2025 and 30/09/2025")
    assert sum(r[3] for r in a.results[0].rows) == _net("2025-07-01", "2025-09-30")[1]
