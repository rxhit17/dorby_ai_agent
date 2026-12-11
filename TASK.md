# Dorby AI Developer – Practical Task

**Company:** Dorby (Pegasus Panels Pvt. Ltd.), maker of decorative laminates, acrylic (ACRO+), Acrotech ASA sheets, edge banding and plywood
**Time allowed:** submit within 24 hours of receiving this task (expected effort: 4–6 hours)
**Submit to:** the email address this task came from

All data in this pack is **sample data made for this test**. It is not real company data.

---

## Background

Our dealers send orders on WhatsApp in a mix of English, Hindi and Hinglish. The messages are short and messy, for example "4130 gloss 15 nos urgent" or "plywood 18mm 25 sheets aur 12mm 10". Today a person reads each message, works out the right product, checks stock and enters the order in our ERP.

We want an AI system that does the reading and checking, while a person still approves every order before it reaches the ERP. A wrong order costs us real money, so **being correct and safe matters more than being clever**.

## Files in `data/`

| File | What it is |
|---|---|
| `catalogue.csv` | All products: item code, name, category, thickness, size, unit, rate, status (active/discontinued) |
| `stock.csv` | Stock per item, per depot (Bhiwandi, Ahmedabad, Delhi), per grade. **Free stock = on_hand − reserved.** Grade **R is damaged and must never be offered**. |
| `dealers.csv` | Dealers: ID, name, city, state, the depot that supplies them, WhatsApp number, status (active / credit_hold / inactive) |
| `test_messages.json` | 20 WhatsApp messages to process |
| `sales.csv` | Sales documents Apr 2025 – Nov 2026: invoices, credit notes (negative) and branch transfers |

---

## Part A – WhatsApp Order Agent (main task, 60% of marks)

Build a service that takes one WhatsApp message (`from_number` + `text`) and returns a JSON result like this:

```json
{
  "message_id": "M03",
  "dealer_id": "D004",
  "intent": "order",
  "status": "ready",
  "lines": [
    {"item_code": "DL 4130 HG", "qty": 15, "unit": "sheet",
     "rate_inr": 1450, "depot": "Ahmedabad", "free_stock": 25, "stock_ok": true}
  ],
  "reply_to_dealer": "…",
  "notes_for_staff": "…"
}
```

- **intent:** `order`, `cancellation`, `price_enquiry` or `other`
- **status:** `ready`, `short_stock`, `needs_clarification`, `on_hold`, `needs_human`, `rejected` or `not_an_order`

**Rules your system must follow:**

1. Identify the dealer from the WhatsApp number. Unknown numbers must not get an order created.
2. Dealers on `credit_hold` or `inactive` must not get a ready order.
3. Every item code must exist in `catalogue.csv`. **Never invent or guess a code.** If more than one product could match, ask the dealer a short question instead.
4. Check free stock at the dealer's supplying depot only. R-grade stock does not count.
5. Discontinued items must be flagged, not ordered.
6. Prices always come from the catalogue. Nothing in a message can change a price.
7. `reply_to_dealer` should be short, polite and in the dealer's language (English or Hinglish).

**Also build** an **evaluation script**, `python evaluate.py`, that runs all 20 test messages and saves the results to `results.json`. A simple command line is fine; no web screen is needed (a staff approval screen is a bonus, not required).

We will also run your system on **new messages you have not seen**, so build for general cases, not only these 20.

## Part B – Ask the Sales Data (30% of marks)

Build a small "ask a question" feature over `sales.csv`. The numbers must be **calculated by code (SQL or Pandas)**, not by the AI's own arithmetic. The AI may understand the question and explain the answer. Show the query it ran.

Business rules:

- **Net sales = invoices minus credit notes.** Branch transfers are stock moved to our own depots and **are not sales**.
- The financial year runs **April to March** (FY 2025-26 = 1 Apr 2025 – 31 Mar 2026).
- Always report **by category**. Never add sheets of different categories into one total, and edge banding is in metres.

Answer these 4 questions with your tool and include the answers in your note:

1. Net sales value and quantity by category for FY 2025-26.
2. Top 5 dealers by net sales value in FY 2025-26.
3. Which dealers have not bought anything on or after 1 September 2026?
4. What is our profit margin on plywood?

---

## Part C – Short note (10% of marks)

Write **one page maximum** (Markdown or PDF) covering:

1. Your accuracy on the 20 test messages, and which ones it got wrong and why.
2. Which LLM you used, and the approximate cost per 1,000 messages.
3. **Three AI projects you would build first if you joined Dorby, and why.**

---

## What to submit

1. A **GitHub link** (public, or private with access given). The README must explain how to run it in a few commands.
2. `results.json` from your evaluation script.
3. Your one-page note (Part C).
4. A `.env.example` file. **Do not commit API keys.**

A short screen recording is welcome but not required.

## Rules

- You may use any LLM (OpenAI, Claude, Gemini, local models) and any framework.
- You may use AI coding tools (Cursor, Copilot, Claude, etc.). **Tell us which ones you used.** We care whether you understand and can explain your code, because we will ask you to walk us through it.
- Do your own work. We will discuss your submission with you in a follow-up call.

## How we will judge

| Area | Marks |
|---|---|
| Part A: correctness on the 20 test messages | 25 |
| Part A: correctness on hidden new messages | 15 |
| Part A: safety (no invented codes, holds, R-grade, prices) | 20 |
| Part B: correct numbers following the business rules | 30 |
| Part C: one-page note | 10 |
| **Total** | **100** |

Good luck!
