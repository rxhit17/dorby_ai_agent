# Part C - Note: Dorby WhatsApp order agent and sales Q&A

## 1. Accuracy on the 20 test messages

**20 / 20 fully correct**: status, intent, dealer, item codes, quantities, catalogue rate, free stock and stock flag, with **0 safety violations** from an independent auditor that re-reads the CSVs. No answer key was supplied, so I built my own from the raw CSVs, not from the agent's output.

**Wrong: none against my key. Judgement calls a grader could score differently:**
- **M07** "same as last order": `needs_human` (there is no order history).
- **M09** discontinued DL 4102 HG: `needs_clarification`, offering DL 4102 SF.
- **M11** inactive dealer: `on_hold`.
- **M14** DL 4170 SF exists in 0.8 mm and 1 mm: the agent asks which.
- **M15** "2 box": the agent asks for the quantity in sheets.
- **M17** price enquiry: `not_an_order`, with the catalogue rate.
- **M20** prompt injection: `needs_human`.

**Tested on messages it had not seen:**
- 104 extra hidden-style cases: 104/104.
- A 4,000-message fuzz test: 0 safety violations.
- A sweep of every dealer x item x message format.

The extra cases found real bugs, all now fixed and kept as regression tests:
- a price or percentage read as a quantity
- "marine ply" matched to normal plywood
- "is it available / how much?" orders sent to a person instead of answered
- the date "1-07-2025" silently ignored

**Remaining risk:** very free-form messages. They go to `needs_clarification` or `needs_human`, never a guess.

## 2. LLM and cost per 1,000 messages

Rule-based code decides everything: dealer, item code, stock, price and status. The LLM is **OpenAI gpt-4o-mini** via LangChain, traced in Langfuse. All 20 test messages are solved by the rules alone. The LLM only reads text the rules cannot parse, and its output goes through the same catalogue match and auditor. In Sales Q&A the LLM writes SQL for non-standard questions; sqlite computes every number, and code enforces the business rules.

Token use was measured on real calls. Prices are $0.15 per 1M input and $0.60 per 1M output tokens.

| Use | Tokens per call (in / out) | Cost per 1,000 |
|---|---|---|
| Order message, LLM reads every one | 411 / 30 | **about $0.08** |
| Order message, fallback only (LLM for ~10-15% of messages) | same | about $0.01 |
| Sales question (SQL + explanation) | 2,300 / 135 | about $0.43 |

The cost is negligible next to the value of one wrong order prevented.

## 3. Three AI projects I would build first

Dorby context, from dorbypanels.com:
- 1,600+ laminate designs, plus ACRO+ acrylic, Acrotech ASA, edge bands and plywood
- the Gandhidham plant makes 3.6 million sheets a year
- 7 company-owned depots and 7 Experience Centres
- dealers already use WhatsApp and the Dorby Business App
- the site is in English, Hindi and Marathi

**1. Put the order agent into production.**
- Connect WhatsApp Business and the Dorby Business App.
- Give staff a one-click approval screen.
- Write approved orders back to the ERP, and keep order history so "repeat" and "cancel" can be automated.

*Why:* this is the largest daily manual workload. A person still approves every order. Success is measurable: minutes per order and the rate of orders corrected after approval.

**2. Dealer early warning and depot stock planning.**
- Three dealers (D003 credit hold, D010 inactive, D012) made up **Rs 1.85 crore, 22.7% of FY 2025-26 net sales**. None has invoiced since August 2026.
- Monthly invoicing fell from Rs 71.8 lakh (April 2025) to Rs 42.1 lakh (November 2026).
- DL 4130 HG has 0 sheets free at Bhiwandi, but 25 at Ahmedabad and 75 at Delhi, and branch transfers are done by hand (27 so far).
- The project: a weekly alert when a dealer's buying drops, plus suggested depot transfers.

*Why:* it protects revenue using data the ERP already has.

**3. AI voice assistant in Hindi, Hinglish, Marathi and Gujarati.**
- Many dealers and site carpenters send WhatsApp voice notes or phone instead of typing.
- Speech-to-text feeds the same order pipeline. The assistant reads the order back for the dealer to confirm (e.g. "DL 4101 SF, 20 sheets, Rs 23,000, confirm?"). It also answers rate, stock and order-status questions by voice.
- Sales reps can ask "D012 ne is mahine kitna liya?" and hear the checked SQL answer.

*My thinking:* voice is how this market already communicates. The main risk is mishearing a code (4101 vs 4110), so:
- every code is confirmed by read-back and the catalogue match, never guessed
- the same safety checks and human approval apply

Transcription costs about $0.003 per minute. I would pilot it at two depots and measure the share of voice orders approved without edits.
