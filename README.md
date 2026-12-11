# Dorby AI Task - WhatsApp Order Agent + Sales Q&A

Original assignment: see `TASK.md`.

## Principle: "the LLM reads, the code decides"
Every order goes through a fixed, deterministic pipeline. An LLM (LangChain, optional) may only help *read* messy text; its output is untrusted and passes through the same catalogue matcher, and a separate `Auditor` re-checks every result against the raw CSVs before it is returned.

Order of checks: dealer lookup (unknown number -> `rejected`, nothing parsed) -> prompt-injection check -> intent -> extract lines -> catalogue match (ambiguous/unknown -> ask, never guess) -> quantity/unit -> free stock at the dealer's supplying depot (grade A only, on_hand - reserved) -> catalogue price -> credit-hold/inactive -> status -> Auditor.

## Run (no API key needed)
```
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python evaluate.py --extra          # writes results.json (+ extra_results.json), prints accuracy + safety
python ask.py --assessment          # Part B -> part_b_answers.md / .json
python ask.py                       # interactive sales Q&A (free-form questions need an LLM key)
python process_message.py --from +919800000001 "4101 SF 10 sheets"
pytest -q                           # 253 tests (always offline: no LLM, no Langfuse)
```
Optional LLM fallback / Langfuse: `pip install -r requirements-llm.txt`, copy `.env.example` to `.env`, set keys and `EXTRACTION_MODE=fallback` (or `hybrid`, where LLM and rules must agree or the message goes to `needs_human`). 

## Staff web page (optional)
```
pip install fastapi uvicorn
uvicorn api:app                     # open http://127.0.0.1:8000/
```
One HTML page (`static/index.html`, plain HTML/CSS/JS, no build step) served by the same FastAPI app as the JSON API. Two tabs: **Order agent** (pick a dealer or paste a number, type a message -> status badge, lines with rate and free stock, reply to dealer, staff notes) and **Sales Q&A** (question -> answer, tables, and the SQL that ran). The page only displays results; it calls `POST /message` and `POST /api/ask`, so it uses exactly the same code as `evaluate.py` and `ask.py`.

## Part C note
`Part_C_Note.pdf` (one page; same text in `NOTE.md`): accuracy, LLM + measured cost per 1,000 messages, three AI projects for Dorby.

## Layout
`order_agent/` store (CSV), textutil, intent, matcher, extract, replies, guard (Auditor), llm (LangChain), tracing (Langfuse), pipeline. `sales_qa/` engine (sqlite, `net_sales` view), router, ask. `api.py` + `static/index.html` (optional web page). `tests/`. `expected_answers.json` is MY OWN key for the 20 messages (none was supplied). `extra_messages.json` has 104 extra hidden-style cases.

## Key decisions
- credit_hold and inactive dealers -> `on_hold`; unknown number -> `rejected`; price enquiry -> `not_an_order` with catalogue rate; cancellation, repeat orders, dealer-quoted prices/discounts, injection -> `needs_human`.
- Stock questions: with product + quantity ("4125 oak 10, is this available? how much?") the message is an order and goes through the normal stock/price checks, and the reply answers both questions. With a product but no quantity ("Is 4101 SF available?", "4101 ka stock hai?") -> `not_an_order`: available / out of stock at the dealer's own depot (never a number, never another depot) + catalogue rate per sheet or metre; if a code matches a few products, each is answered. No product ("stock hai?") or a dealer-quoted price -> `needs_human`. "1 sheet ka rate kya hai" stays a price question.
- An order that also asks the price ("how much it cost", "kitne ka padega", "rate bhi batao") stays an order with the same status; the reply adds the catalogue rate and line totals (and the value of the available quantity when stock is short). A rate written by the dealer ("rate 1000 lagao") is still a negotiation -> `needs_human`. Dealers on hold get no prices. "How much stock" is a stock question, not a price question.
- Discontinued item: alternative exists -> `needs_clarification`, none -> `rejected`.
- Same design in two thicknesses (e.g. DL 4170 SF vs 1MM) always asks unless thickness is written.
- Unstocked variants (marine, BWP, MDF...) never fall back to a different product.
- Part B questions: standard questions (the 4 assessment questions, net sales by category/dealer/state/month, top dealers, lapsed dealers, margin) use fixed, tested SQL. When an LLM key is set, a standard query answers only if it understands EVERY word of the question; any other word ("top 5 state", "bought", "most", a city...) sends the question to the LLM so the query matches what was asked. Any other question uses **guarded Text-to-SQL** when an LLM key is set (`sales_qa/text_to_sql.py`): the LLM writes the query, sqlite computes every number, and code enforces the rules - a separate read-only database with only rule-checked tables (the raw sales table with branch transfers is not in it), no sums or rankings of quantity across sheets/metres/categories, net (not invoice-only) sales, products grouped by item code, sales never mixed with branch transfers, and an explanation that may only use numbers from the result. The page labels each answer "Standard query" or "LLM-generated SQL (checked)" and always shows the SQL. Requests to change data, and margin/profit questions, never reach the LLM.
- Part B period: the page has a From/To calendar (plus FY 2025-26 / FY 2026-27 / All data buttons). A calendar period always wins over dates in the question; standard queries get it as parameters, and LLM-written SQL runs on a database that only holds rows of that period, so it cannot look outside it. Dates in text: dd-mm-yyyy, dd/mm/yyyy, "1 September 2026", "from X to Y", "between X and Y", "in 2026" (calendar year), FY 2025-26. A date that cannot be read (e.g. 31-02-2026) is never ignored silently: the user is asked to use the calendar.
- Part B: net sales = invoices + credit notes; branch transfers excluded; `CN/00238` (against a depot, not a dealer) excluded; FY Apr-Mar; breakdown by category; no cost data, so margin is reported as not computable.

## Limitations (honest)
- Accuracy is measured against my own key; some judgement calls may differ from graders'.
- The LangChain/Langfuse paths were tested with stubs, not a live account.
- Rules cover common Hindi/Hinglish/English patterns; very free-form messages go to a human instead of being guessed.

## AI tools used
Built with the help of Claude (Claude Code). <!-- confirm/edit this line before submitting -->
