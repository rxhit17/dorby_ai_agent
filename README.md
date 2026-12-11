# Dorby AI Task: WhatsApp Order Agent + Sales Q&A

An AI system for Dorby (Pegasus Panels) with three parts:

- **Part A: WhatsApp order agent.** Reads dealer messages in English, Hindi or Hinglish. Finds the dealer and the product, checks stock at the dealer's own depot, takes the price from the catalogue, and returns a status plus a reply for the dealer. A person approves every order before it reaches the ERP.
- **Part B: Sales Q&A.** Answers questions about `sales.csv`. Every number is calculated by SQL, and the SQL is always shown.
- **Part C: one-page note.** [`Part_C_Note.pdf`](Part_C_Note.pdf), with the same text in [`NOTE.md`](NOTE.md).

The original assignment is in [`TASK.md`](TASK.md).

**Core principle: the LLM reads, the code decides.** Status, item code, quantity, price, stock and dealer are always decided by plain Python reading the CSV files. The LLM is optional. **Everything works without an API key.**

---

## Quick start (about 5 minutes, no API key needed)

### 1. Prerequisites

- **Python 3.10 or newer.** Check with `python --version`.
- **Git.**

### 2. Get the code

```bash
git clone https://github.com/rxhit17/dorby_ai_agent.git
cd dorby_ai_agent
```

### 3. Create a virtual environment and install

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-llm.txt
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-llm.txt
```

`requirements-llm.txt` installs everything: tests, web page, and the optional LLM and Langfuse packages. For the bare minimum (no web page, no LLM), use `pip install -r requirements.txt` instead.

### 4. Run the evaluation (Part A)

```bash
python evaluate.py --extra
```

This processes the 20 test messages plus 104 extra cases. It writes `results.json` and `extra_results.json`, then prints accuracy and the safety check. Expected output:

```
20 test messages: fully correct 20/20 | ...
extra hidden-style cases: fully correct 104/104 | ...
SAFETY: PASS (0 violations)
```

### 5. Answer the sales questions (Part B)

```bash
python ask.py --assessment
```

This answers the 4 assessment questions and writes `part_b_answers.md` and `part_b_answers.json`. Each answer includes the SQL that ran.

### 6. Run the tests

```bash
pytest -q
```

This runs 253 tests. They are always offline: no LLM calls and no Langfuse, even if a `.env` file with keys exists.

---

## Start the web app

```bash
uvicorn api:app
```

Open **http://127.0.0.1:8000/** in your browser. Stop the server with `Ctrl + C`.

The page is plain HTML/CSS/JS served by the same FastAPI app, so there is no build step. It has two tabs:

| Tab | What you can do |
|---|---|
| **Order agent** | Pick a dealer (or paste any phone number), type a WhatsApp message (or load one of the 20 samples), then click **Process message**. You see the status badge, the order lines with rate and free stock, the reply to the dealer, and the staff notes. |
| **Sales Q&A** | Type a question, or click Q1-Q4. Optionally pick a period in the **From / To calendar** (or FY 2025-26 / FY 2026-27 / All data). Click **Ask**. You see the answer, the result table and the SQL that ran. **Clear** resets the question, the calendar and the answer. |

To use another port, run `uvicorn api:app --port 8001`. For automatic reload while editing code, run `uvicorn api:app --reload`.

**JSON API**, used by the page and usable directly:

| Method | Path | Body / purpose |
|---|---|---|
| `POST` | `/message` | `{"from_number": "+919800000004", "text": "4130 gloss 15 nos urgent"}` returns the order result |
| `POST` | `/api/ask` | `{"question": "...", "start_date": "2025-04-01", "end_date": "2026-03-31"}` (dates optional) returns the answer, tables and SQL |
| `GET` | `/api/dealers`, `/api/samples`, `/api/sales/range`, `/health` | Helpers for the page |

---

## Optional: turn on the LLM and Langfuse tracing

**1. Copy the example settings file.**

| Shell | Command |
|---|---|
| Windows PowerShell | `copy .env.example .env` |
| macOS / Linux | `cp .env.example .env` |

**2. Open `.env` and fill in the settings.**

```ini
EXTRACTION_MODE=fallback       # rules | fallback | hybrid
LLM_PROVIDER=openai            # openai | anthropic
OPENAI_API_KEY=sk-...          # or ANTHROPIC_API_KEY=...
OPENAI_MODEL=gpt-4o-mini
LANGFUSE_PUBLIC_KEY=pk-lf-...  # optional tracing
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com   # or https://us.cloud.langfuse.com
```

**3. Restart the app** (`uvicorn api:app`). Your keys are read from `.env`.

**What each `EXTRACTION_MODE` does:**

| Mode | Behaviour |
|---|---|
| `rules` | No LLM at all. Fully deterministic. |
| `fallback` | The LLM only reads messages the rules could not understand. Its output still goes through the same catalogue matcher and safety auditor. |
| `hybrid` | The LLM reads every order too. If it disagrees with the rules, the message goes to a person (`needs_human`). |

**With a key, the Sales Q&A also answers free-form questions**, such as "top 5 states", "how much did D012 pay?" or "which laminate sold the most sheets?". It uses *guarded Text-to-SQL*, explained in [How it works](#how-it-works).

> `.env` is in `.gitignore`. **Never commit API keys.**

---

## Command reference

| Command | What it does |
|---|---|
| `python evaluate.py` | Runs the 20 test messages and writes `results.json` |
| `python evaluate.py --extra` | The same, plus 104 extra hidden-style cases (`extra_results.json`) |
| `python evaluate.py --mode rules` | Forces the deterministic reader (no LLM calls) |
| `python evaluate.py --mode hybrid` | LLM + rules cross-check (needs an API key) |
| `python process_message.py --from +919800000004 --text "4130 gloss 15 nos urgent"` | Processes one message and prints the JSON |
| `python ask.py --assessment` | Answers the 4 Part B questions and writes `part_b_answers.md` / `.json` |
| `python ask.py "Top 5 dealers by net sales value in FY 2025-26"` | Asks one sales question |
| `python ask.py` | Interactive sales Q&A (empty line to quit) |
| `python ask.py --no-llm "..."` | Uses only the standard, tested queries |
| `pytest -q` | Runs all tests (offline) |
| `uvicorn api:app` | Starts the web app at http://127.0.0.1:8000/ |

---

## How it works

### Part A: order pipeline (fixed order of checks)

```
dealer lookup -> injection check -> intent -> extract lines -> catalogue match -> qty/unit
   -> free stock at the dealer's depot -> catalogue price -> hold / negotiation check -> status -> Auditor
```

- **Dealer:** matched on the last 10 digits of the phone number. An unknown number gives `rejected`, and nothing is parsed.
- **Catalogue match:** filters by code, category, finish, colour, thickness and width. One match means the item is found. Several matches mean the agent asks the dealer. No match means "not found". **A code is never invented or guessed.**
- **Stock:** `on_hand - reserved`, **grade A only** (grade R is damaged), at the **dealer's supplying depot only**.
- **Prices:** always from `catalogue.csv`. A price, discount or "free" written by the dealer goes to `needs_human`.
- **Auditor** (`order_agent/guard.py`): independently re-reads the raw CSVs. It blocks any result that breaks a rule and sends it to a person instead.

Statuses: `ready`, `short_stock`, `needs_clarification`, `on_hold`, `needs_human`, `rejected`, `not_an_order`.

### Part B: sales Q&A

- **Business rules:**
  - net sales = invoices + credit notes (credit notes are stored as negatives)
  - **branch transfers are not sales**
  - credit note `CN/00238` (raised against a depot, not a dealer) is excluded
  - financial year = April to March
  - always reported **by category**, with edge banding in metres, never added to sheets
- **Standard questions** use fixed, tested SQL: the 4 assessment questions, net sales by category, dealer, state or month, top dealers, lapsed dealers, and margin. Margin is reported as *not computable*, because there is no cost data.
- **Any other question** (needs an API key) uses **guarded Text-to-SQL** (`sales_qa/text_to_sql.py`). The LLM writes the SQL and sqlite computes the numbers. Code enforces the rules:
  - The query runs on a **separate read-only database** that only holds rule-checked tables. The raw sales table, with its branch transfers, is not in it.
  - It is rejected if it adds or ranks quantities across sheets, metres or categories, sums invoices only (sales must be net), groups products by name instead of item code, or mixes sales with branch transfers.
  - The LLM's explanation may only use numbers that appear in the result.
  - Requests to change data, and margin/profit questions, never reach the LLM.
- **Calendar period:** always wins over dates written in the question. LLM-written SQL runs on a copy of the data that only contains that period.

---

## Project layout

```
api.py                  FastAPI app: JSON API + serves static/index.html
static/index.html       Web page (two tabs), plain HTML/CSS/JS
evaluate.py             Part A evaluation -> results.json
process_message.py      Process one message from the command line
ask.py                  Part B command line
order_agent/            store (CSV), textutil, intent, matcher, extract, replies,
                        guard (Auditor), llm (LangChain), tracing (Langfuse), pipeline
sales_qa/               engine (sqlite + net_sales view), router (standard queries),
                        text_to_sql (guarded Text-to-SQL), ask
tests/                  253 offline tests (safety, property sweep, fake-LLM tests, Part B)
data/                   The CSV files and test messages from the assignment (unchanged)
expected_answers.json   My own answer key for the 20 messages, built from the CSVs
extra_messages.json     104 extra hidden-style test cases
results.json            Output of evaluate.py
part_b_answers.md/.json Output of ask.py --assessment
Part_C_Note.pdf         Part C one-page note (same text in NOTE.md)
WALKTHROUGH.md          Talking points for the follow-up call
```

---

## Key decisions

- **Dealer status:**
  - `credit_hold` or `inactive` → `on_hold`
  - unknown number → `rejected`
- **Sent to a person (`needs_human`):** cancellations, repeat-order requests, prices or discounts quoted by the dealer, and prompt injection.
- **Price enquiry** ("rate kya hai 4110 matte ka") → `not_an_order`, with the catalogue rate.
- **Order that also asks the price or stock** ("4125 oak 10, is this available? how much?") → still an order, with the normal checks. The reply adds the rates and totals, and says whether everything is available.
- **Stock question without a quantity:**
  - "Is 4101 SF available?" → `not_an_order`. The reply says available or out of stock at the dealer's own depot (never a number, never another depot), plus the rate per sheet or metre.
  - "stock hai?" (no product) → `needs_human`.
- **Discontinued item:** if an active alternative exists → `needs_clarification`, offering it; if not → `rejected`.
- **One design, two thicknesses** (DL 4170 SF vs DL 4170 SF 1MM): always ask, unless the thickness is written.
- **Variants Dorby doesn't stock** (marine, BWP, MDF…): never matched to a different product.

---

## Testing and accuracy

- **Test messages:** 20/20 fully correct against my own answer key (none was supplied). The key was built from the CSVs, not from the agent's output.
- **Extra cases:** 104/104 (typos, Hinglish, Devanagari digits, unit traps, grade R stock, depot traps, injection…).
- **Safety:** a 4,000-message fuzz test with 0 violations, and a property sweep over every dealer x item x format.
- **Part B:** answers re-computed independently in plain Python. The Text-to-SQL checks are tested with a fake LLM.

## Troubleshooting

| Problem | Fix |
|---|---|
| PowerShell: "running scripts is disabled" when activating | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again |
| `python` not found (Windows) | Use `py` instead of `python` |
| `uvicorn` not found | Activate the venv first, or run `python -m uvicorn api:app` |
| Port 8000 already in use | `uvicorn api:app --port 8001` |
| Free-form sales questions give "I can answer: ..." | No LLM key is set: add one to `.env` (see [Optional: turn on the LLM and Langfuse tracing](#optional-turn-on-the-llm-and-langfuse-tracing)) |

## Limitations

- Accuracy is measured against my own key. Some judgement calls (M07, M09, M11, M14, M15, M17, M20) may be scored differently by graders.
- The rules cover common English, Hindi and Hinglish patterns. Very free-form messages go to a person instead of being guessed.
- The LLM paths were tested live with OpenAI gpt-4o-mini and Langfuse, but different models or phrasings can behave differently. Every LLM output is re-checked by code.

## AI tools used

Built with the help of Claude (Claude Code). <!-- confirm/edit this line before submitting -->
