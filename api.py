"""HTTP service + staff web page (optional).   pip install fastapi uvicorn   then:

    uvicorn api:app --reload          # open http://127.0.0.1:8000/

    curl -X POST localhost:8000/message -H "content-type: application/json" \
         -d '{"from_number":"+919800000004","text":"4130 gloss 15 nos urgent"}'

The web page (static/index.html) is plain HTML/CSS/JS served by this app: no build step.
It only DISPLAYS what the pipeline and the sales engine return; it decides nothing.
Every order is only a *proposal*: a person approves it before it reaches the ERP.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from order_agent.pipeline import process_message
from order_agent.store import DATA_DIR, get_store
from sales_qa.ask import SalesAssistant

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Dorby WhatsApp order agent")
_sales: Optional[SalesAssistant] = None
_sales_lock = threading.Lock()  # one question at a time on the shared sqlite connection


class Incoming(BaseModel):
    from_number: str
    text: str
    message_id: Optional[str] = "API"


class Question(BaseModel):
    question: str
    start_date: Optional[str] = None      # calendar "From" (YYYY-MM-DD); wins over dates in the text
    end_date: Optional[str] = None        # calendar "To"


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/message")
def message(m: Incoming):
    return process_message(m.message_id or "API", m.from_number, m.text)


@app.get("/api/dealers")
def dealers():
    """Dealer list for the page's drop-down (no phone digits beyond what dealers.csv holds)."""
    return [{"dealer_id": d.dealer_id, "name": d.name, "city": d.city, "depot": d.depot,
             "status": d.status, "phone": "+91" + d.phone} for d in get_store().dealers.values()]


@app.get("/api/samples")
def samples():
    """The 20 test messages, so staff can load one with a click."""
    path = DATA_DIR / "test_messages.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


@app.get("/api/sales/range")
def sales_range():
    """First and last document date, so the calendar only offers dates that have data."""
    global _sales
    with _sales_lock:
        if _sales is None:
            _sales = SalesAssistant()
        return {"from": _sales.db.data_from, "to": _sales.db.data_to}


@app.post("/api/ask")
def ask(q: Question):
    global _sales
    with _sales_lock:
        if _sales is None:
            _sales = SalesAssistant()
        a = _sales.ask(q.question, q.start_date or None, q.end_date or None)
    return {
        "question": q.question,
        "answerable": a.answerable,
        "source": "llm_sql" if a.plan.get("fn") == "text_to_sql" else "standard",
        "summary": a.summary,
        "results": [{"title": r.title, "sql": r.shown_sql(), "columns": r.columns,
                     "rows": [list(row) for row in r.rows]} for r in a.results],
        "notes": a.notes,
    }
