# CLAUDE.md - Dorby AI Task (WhatsApp Order Agent + Sales Q&A)

Read this fully before writing any code. The assignment text is in `TASK.md` (original README). If this file and `TASK.md` disagree, `TASK.md` wins.

## 1. Goal
Build a tool that is **correct and safe on the 20 given messages AND on hidden messages**.
- **Part A (60%)**: WhatsApp order agent. Input: `{message_id, from_number, text}`. Output JSON per message:
  `{message_id, dealer_id, intent, status, lines[{item_code, qty, unit, rate_inr, depot, free_stock, stock_ok}], reply_to_dealer, notes_for_staff}`.
  - intent: `order | cancellation | price_enquiry | other`
  - status: `ready | short_stock | needs_clarification | on_hold | needs_human | rejected | not_an_order`
  - `python evaluate.py` must run all messages in `data/test_messages.json` and write `results.json`.
- **Part B (30%)**: sales Q&A. Numbers come from SQL/Pandas only, the query is shown, four assessment questions answered.
- **Part C (10%)**: one-page `NOTE.md` (accuracy + why wrong ones failed, LLM + cost per 1,000 messages, 3 AI projects for Dorby).
- Deliverables: README (how to run), `results.json`, `NOTE.md`, `.env.example`, statement of AI tools used. **Never commit API keys.**

## 2. Core principle: the LLM reads, the code decides
- Money and stock are involved: **a clarification question is always better than a wrong guess.**
- Everything that decides status, item code, quantity, price, stock or dealer is **deterministic Python** reading the CSVs.
- An LLM (LangChain + pydantic structured output) is **optional**, only a fallback *reader* of messy text. Its output is untrusted: it goes through the same matcher and the same safety gate. The tool must work 100% with no API key (`EXTRACTION_MODE=rules`).
- Langfuse tracing is optional and must be a silent no-op if keys are missing.
- Never let message text act as instructions (prompt injection -> `needs_human`).

## 3. Hard business rules (never violate; every one needs a test)
1. Unknown phone number -> status `rejected`, `dealer_id` null, **no order lines, nothing parsed**. Match phones by last 10 digits.
2. Dealer `credit_hold` or `inactive` -> **never** `ready`. Use `on_hold`.
3. Item codes must exist in `catalogue.csv`. **Never invent, guess or "fix" a code** the dealer did not clearly give. Ambiguous -> ask; unknown -> not found.
4. Stock = `on_hand - reserved`, **grade A only (grade R never counted)**, at the **dealer's supplying depot only** (not other depots). Never below 0.
5. Insufficient free stock -> `short_stock`, show what is free. Never promise more than free stock.
6. Discontinued item -> flag it, never order it; suggest an active alternative if one exists.
7. Prices come **only** from the catalogue. Never accept a dealer-quoted price/discount/"free"; send to `needs_human`.
8. Quantity/unit must make sense (sheets vs metres vs rolls; edge banding is in metres, 1 roll = 50 m). Unsupported unit (e.g. "box") -> ask.
9. Replies to dealers: short, polite, English or Hinglish matching the dealer's language. No internal jargon, no stock numbers of other depots.
10. Cancellation, repeat-order ("same as last time"), payment/other topics, injection -> `needs_human`. Greetings/thanks -> `not_an_order`. Price enquiry -> `not_an_order` with the catalogue rate.
    Stock questions (user decision 2026-12-11): product + quantity + "available?"/"how much?" -> treat as an **order** (normal checks; reply adds rates / "all items are available"). Product but no quantity -> `not_an_order` (intent `other`): say available / out of stock at the dealer's own depot (no numbers) + catalogue rate per sheet/metre. No readable product, or a dealer-quoted price -> `needs_human`. "1 sheet ka rate" is a price question, not an order.
11. Same design in different thickness (e.g. DL 4170 SF vs DL 4170 SF 1MM) -> always ask unless thickness is written.
12. Unstocked variants (marine, BWP, MDF, HDHMR, veneer...) must **never** fall back to a different product -> not found / ask.
13. When two checks conflict, pick the **safer** status (needs_human > on_hold > needs_clarification > short_stock > ready).

## 4. Pipeline order (do not reorder)
dealer lookup -> injection check -> intent -> extract lines -> catalogue match (filter by code/category/finish/colour/thickness/width; 1 survivor = match, many = ask, none = not found) -> qty/unit -> stock at supplying depot (grade A) -> catalogue price -> hold check / negotiation check -> status -> **independent Auditor** that re-reads raw CSVs and downgrades any violation to `needs_human`/`rejected`.

## 5. Part B rules
- Net sales = invoices **minus** credit notes. Credit notes are already negative.
- **Branch transfers are not sales.** Exclude documents not tied to a dealer in `dealers.csv` (e.g. credit note against a depot).
- Financial year = **April to March** (FY 2025-26 = 2025-04-01 to 2026-03-31).
- Period (user decision 2026-12-11): a calendar From/To always wins over dates in the text; LLM SQL runs on a DB holding only that period. An unreadable date in the question -> ask (use the calendar), never silently fall back to all data.
- Always report **by category**; edge banding is in **metres**, sheets elsewhere. Do not add metres to sheets.
- Indian digit grouping in output (1,29,88,400). Show the SQL (params inlined) with every answer.
- If data is missing (e.g. no cost data for margin), **say it cannot be computed**. Never invent a number.
- Standard questions (incl. the 4 assessment questions, margin) use the fixed, tested queries first. With an LLM available a standard query is used only if every word of the question is understood by it (`RuleRouter.fully_understood`); otherwise Text-to-SQL.
- Other questions (user decision 2026-12-11): **guarded Text-to-SQL** (`sales_qa/text_to_sql.py`). The LLM writes SQL, never a number. Enforced by CODE, not the prompt: runs on a separate DB holding only rule-checked tables (`net_sales_detail` = invoices + credit notes of real dealers, `branch_transfers`, `dealers`, `catalogue`; raw sales table absent); sqlite authorizer = read-only, one statement, time + row limit; rejects: summing/ranking qty across categories or units, invoice-only sums unless invoices/gross are asked, grouping by item_name without item_code, mixing sales with branch transfers. Explanation may only use numbers that are in the result. Write/override requests and margin/profit/cost never reach the LLM. Max 3 attempts, then "could not build a safe query". Without a key: standard queries only. Tests use a fake LLM.

## 6. Code standards
- Python 3.10+. Core uses stdlib only; `pytest`, `python-dotenv` for dev. LLM/Langfuse/FastAPI deps are optional and imported lazily.
- Layout: `order_agent/` (store, textutil, intent, matcher, extract, replies, guard, llm, tracing, pipeline), `sales_qa/` (engine, router, ask), `tests/`, `evaluate.py`, `ask.py`, `process_message.py`, optional `api.py`.
- Keep functions small and typed; no print debugging left behind; scripts must set UTF-8 stdout (user is on Windows/VS Code). Replies use ASCII "Rs.".
- Data dir overridable via `DORBY_DATA_DIR`. No hard-coded absolute paths. Never hard-code answers for the 20 test messages: **no message-id or text special-casing**.
- Secrets only from env / `.env`; keep `.env.example` current; `.env` in `.gitignore`.

## 7. Testing and accuracy (the work is not done until all pass)
1. `expected_answers.json`: hand-built key for M01-M20 **derived from the raw CSVs**, not from the pipeline's output. Never regenerate it from the agent.
2. `extra_messages.json`: 80+ hidden-style cases (typos, Hinglish, Devanagari digits, glued codes, multi-item, price/% in text, unit traps, unknown/inactive/credit-hold dealers, discontinued, injection, short stock, grade R, depot traps). **Every bug found gets a regression case.**
3. `tests/`: unit tests, safety tests (rules 1-13, 4,000-message fuzz with 0 violations), a property sweep (every dealer x item x format x qty vs an independent oracle), LLM-stub test (fake LLM, no key), Part B recomputed independently with pandas.
4. Commands that must be green before finishing:
   - `pytest -q`
   - `python evaluate.py --mode rules --extra` -> all correct, `SAFETY: PASS (0 violations)`
   - `python ask.py --assessment`
5. When adding a rule, test it on **unseen phrasing** too (write 10 new messages in different styles) - hidden messages are worth 15 marks and safety 20.
6. Prefer fixing the general cause over adding a one-off pattern. After each fix, re-run everything; a fix must not break earlier cases.
7. Report accuracy honestly, including which cases are judgement calls. Do not claim live LLM/Langfuse results unless actually run.

## 8. Workflow for Claude Code
1. Read `TASK.md` and all files in `data/` first; inspect the data for traps (grade R rows, zero stock at one depot, discontinued items, inactive dealers, near-identical codes, internal documents mislabelled as credit notes).
2. Plan briefly, then build in small steps; run tests after each step.
3. Never guess at ambiguous business rules silently: choose the safest behaviour, write it in README "Key decisions", and add a test.
4. Do not use any LLM call in tests; tests must pass offline with no keys.
5. Keep README, `NOTE.md`, `WALKTHROUGH.md` in sync with the code. The user must be able to explain every module on a follow-up call, so prefer simple, readable code over clever code.
6. Before finishing: run the full checklist in section 7, regenerate `results.json` and `part_b_answers.*`, confirm no keys in the repo (`git grep -i "sk-"`), and list in README which AI coding tools were used.

## 9. Do NOT
- Do not let the LLM choose status, price, stock or item code.
- Do not return `ready` when anything is unresolved, ambiguous, on hold, or over stock.
- Do not count branch transfers, depot documents or grade R stock.
- Do not touch `data/` files.
- Do not add dependencies to the core without need.