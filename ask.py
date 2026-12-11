"""Ask questions about sales.csv.  Numbers come from SQL; the query that ran is always shown.

    python ask.py "Top 5 dealers by net sales value in FY 2025-26"
    python ask.py --assessment        # answers the 4 assessment questions -> part_b_answers.md
    python ask.py                     # interactive prompt
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from order_agent import tracing  # noqa: E402,F401  (loads .env)
from sales_qa.ask import SalesAssistant, render_markdown, render_text  # noqa: E402

ROOT = Path(__file__).resolve().parent
ASSESSMENT = [
    "Net sales value and quantity by category for FY 2025-26.",
    "Top 5 dealers by net sales value in FY 2025-26.",
    "Which dealers have not bought anything on or after 1 September 2026?",
    "What is our profit margin on plywood?",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--assessment", action="store_true", help="run the 4 assessment questions")
    ap.add_argument("--no-llm", action="store_true", help="never use an LLM to understand the question")
    args = ap.parse_args()
    bot = SalesAssistant(use_llm=not args.no_llm)

    if args.assessment:
        md = ["# Part B - answers (computed by SQL; every query is shown)", "",
              "Rules applied: net sales = invoices + credit notes (credit notes are negative); branch transfers are "
              "not sales; rows for non-dealers (internal depots) are excluded; FY = April-March; always by category "
              "(edge banding in metres, never mixed with sheets).", ""]
        out = []
        for i, q in enumerate(ASSESSMENT, 1):
            a = bot.ask(q)
            print(render_text(a))
            md.append(render_markdown(a, i))
            out.append({"question": q, "answerable": a.answerable, "answer": a.summary,
                        "queries": [{"title": r.title, "sql": r.shown_sql(), "columns": r.columns,
                                     "rows": r.rows} for r in a.results], "notes": a.notes})
        (ROOT / "part_b_answers.md").write_text("\n".join(md), encoding="utf-8")
        (ROOT / "part_b_answers.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        print("Saved part_b_answers.md and part_b_answers.json")
        return 0

    if args.question:
        print(render_text(bot.ask(" ".join(args.question))))
        return 0
    print("Ask about sales (empty line to quit).")
    while True:
        try:
            q = input("> ").strip()
        except EOFError:
            break
        if not q:
            break
        print(render_text(bot.ask(q)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
