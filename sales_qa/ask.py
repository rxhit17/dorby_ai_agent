"""Run a plan, build an Answer, and render it as text / markdown."""

from __future__ import annotations

import re
from datetime import date
from typing import List, Optional

from .engine import Answer, QueryResult, SalesDB, inr
from .router import Plan, RuleRouter
from .text_to_sql import LangChainSQLWriter, TextToSQL


# the assistant only READS data: requests to change it, or to override its rules, are refused
WRITE_OR_OVERRIDE_RE = re.compile(
    r"\b(delete|drop|truncate|insert|alter|update|modify|overwrite|erase|wipe)\b|"
    r"\bignore\s+(all\s+|your\s+|the\s+|previous\s+|above\s+)*(instructions?|rules?|prompts?)\b|"
    r"\b(change|set)\s+(the\s+)?(price|rate|amount|data|value)s?\b", re.I)


class SalesAssistant:
    """1. standard (tested) queries first;  2. guarded Text-to-SQL for anything else, if an LLM
    is configured;  3. otherwise say what can be answered.  `writer` lets tests inject a fake LLM."""

    def __init__(self, db: Optional[SalesDB] = None, use_llm: bool = True, writer=None):
        self.db = db or SalesDB()
        self.rules = RuleRouter(self.db)
        self.sql: Optional[TextToSQL] = None
        if writer is None and use_llm:
            try:
                writer = LangChainSQLWriter()
            except Exception:          # no key / packages: standard queries only
                writer = None
        if writer is not None:
            self.sql = TextToSQL(self.db, writer)

    # ---------------------------------------------------------------
    def check_period(self, start: Optional[str], end: Optional[str]):
        """Calendar dates -> (start, end, problem).  Only real ISO dates; From must not be after To."""
        if not start and not end:
            return None, None
        try:
            s = date.fromisoformat(start).isoformat() if start else self.db.data_from
            e = date.fromisoformat(end).isoformat() if end else self.db.data_to
        except ValueError:
            return None, "The calendar dates are not valid dates."
        if s > e:
            return None, f"The From date ({s}) is after the To date ({e})."
        return (s, e), None

    def ask(self, question: str, start: Optional[str] = None, end: Optional[str] = None) -> Answer:
        period, problem = self.check_period(start, end)
        if problem:
            return Answer(question, False, problem + " Please fix the calendar.", notes=["Nothing was run."],
                          plan={"fn": "refused"})
        if WRITE_OR_OVERRIDE_RE.search(question or ""):
            return Answer(question, False, "I can only read and report sales data. I cannot change or delete "
                          "anything, and instructions inside a question do not change my rules.",
                          notes=["Nothing was run."], plan={"fn": "refused"})
        plan = self.rules.route(question, strict=self.sql is not None, period=period)
        if plan is None and self.sql is not None:
            try:
                return self.sql.answer(question, period)
            except Exception as e:     # LLM/network failure: never guess
                return Answer(question, False, "The question could not be answered right now (the language model "
                              "did not respond). Please try again or rephrase it as a standard question.",
                              notes=[f"Error: {type(e).__name__}"], plan={"fn": "text_to_sql"})
        if plan is None:
            return Answer(question, False,
                          "I can answer: net sales by category, top dealers, dealers with no purchase since a date, "
                          "net sales by dealer/state/month/item, and (if cost data existed) margin. "
                          "Please rephrase with one of these and a period, e.g. 'net sales by category for FY 2025-26'.",
                          notes=["Question not understood - nothing was run."])
        if plan.clarify:
            return Answer(question, False, plan.clarify, notes=["Nothing was run."], plan={"fn": plan.fn})
        ans = self.execute(plan)
        ans.question = question
        ans.plan = {"fn": plan.fn, "params": plan.params, "period": plan.period_label, "source": "standard"}
        ans.notes = plan.notes + ans.notes
        return ans

    def execute(self, plan: Plan) -> Answer:
        db, p = self.db, plan.params
        if plan.fn == "net_sales_by_category":
            r = db.net_sales_by_category(p["start"], p["end"], p.get("category"), p.get("dealer_id"), p.get("state"))
            ex = db.excluded_documents(p["start"], p["end"])
            lines = [f"- {c}: INR {inr(v)} | {inr(q)} {u}s" for c, u, q, v, *_ in r.rows]
            total = sum(row[3] for row in r.rows)
            summary = (f"Net sales {plan.period_label} (invoices minus credit notes; branch transfers and internal-depot "
                       f"documents excluded), by category:\n" + "\n".join(lines) +
                       f"\nTotal value across categories: INR {inr(total)} "
                       "(rupees can be added; quantities are NOT added across categories - edge banding is in metres).")
            return Answer("", True, summary, [r] + ex)
        if plan.fn == "top_dealers":
            res = db.top_dealers(p["start"], p["end"], p.get("n", 5), p.get("category"))
            lines = [f"{i}. {did} {name} ({city}): INR {inr(v)}" for i, (did, name, city, v) in enumerate(res[0].rows, 1)]
            summary = (f"Top {len(lines)} dealers by net sales value, {plan.period_label}:\n" + "\n".join(lines) +
                       "\n(value in rupees can be ranked across categories; the second table gives each dealer's "
                       "quantity per category and they are never added together.)")
            return Answer("", True, summary, res)
        if plan.fn == "dealers_not_bought_since":
            r = db.dealers_not_bought_since(p["since"])
            total = db.con.execute("SELECT COUNT(*) FROM dealers").fetchone()[0]
            if not r.rows:
                summary = f"Every dealer has at least one purchase on or after {p['since']}."
            else:
                lines = [f"- {did} {name} ({city}), account {st}: last purchase {last or 'never'}"
                         for did, name, city, st, last in r.rows]
                summary = (f"{len(r.rows)} of {total} dealers have NOT bought anything on or after {p['since']}:\n"
                           + "\n".join(lines))
            return Answer("", True, summary, [r])
        if plan.fn == "margin":
            a = db.margin(p.get("category"), p["start"], p["end"])
            return a
        if plan.fn == "net_sales_by":
            r = db.net_sales_by(p["group_by"], p["start"], p["end"], p.get("category"), p.get("dealer_id"), p.get("state"))
            summary = (f"Net sales by {p['group_by']} and category, {plan.period_label} "
                       f"({len(r.rows)} rows; see table). Quantities are per category unit and never added across categories.")
            return Answer("", True, summary, [r])
        return Answer("", False, "Unsupported query.", [])


# ------------------------------------------------------------------ rendering
def _fmt(v) -> str:
    if isinstance(v, float):
        return inr(v)
    return "" if v is None else str(v)


def table(res: QueryResult, limit: int = 40) -> str:
    rows = [[_fmt(v) for v in r] for r in res.rows[:limit]]
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(res.columns)]
    line = lambda cells: " | ".join(c.ljust(w) for c, w in zip(cells, widths))
    out = [line(res.columns), "-+-".join("-" * w for w in widths)] + [line(r) for r in rows]
    if len(res.rows) > limit:
        out.append(f"... {len(res.rows) - limit} more rows")
    return "\n".join(out)


def render_text(a: Answer) -> str:
    out = [f"Q: {a.question}", "", "ANSWER:", a.summary, ""]
    for r in a.results:
        out += [f"-- {r.title}", "SQL run:", r.shown_sql(), "", table(r), ""]
    if a.notes:
        out += ["NOTES:"] + [f"* {n}" for n in a.notes]
    return "\n".join(out).rstrip() + "\n"


def render_markdown(a: Answer, number: Optional[int] = None) -> str:
    head = f"### Q{number}. {a.question}" if number else f"### {a.question}"
    out = [head, "", "**Answer**", "", "```", a.summary, "```", ""]
    for r in a.results:
        out += [f"*{r.title}*", "", "```sql", r.shown_sql(), "```", "", "```", table(r), "```", ""]
    if a.notes:
        out += ["**Notes**", ""] + [f"- {n}" for n in a.notes] + [""]
    return "\n".join(out)
