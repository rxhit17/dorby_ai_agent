"""SQL engine over sales.csv (sqlite3, standard library).

Business rules are baked into the `net_sales` VIEW, not left to a prompt:
  * net sales = invoices + credit notes (credit notes are stored as negatives)
  * branch transfers are NOT sales
  * only rows whose dealer_id exists in dealers.csv count.  This also removes
    internal-depot documents that are mislabelled as invoices/credit notes
    (e.g. CN/00238 is a credit note against DEPOT-AHD, an own depot - not a dealer).
  * results are always split by category (+ unit): sheets of different categories
    are never added together, and edge banding is in metres.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

CATEGORIES = ["ASA Acrotech", "Acrylic ACRO+", "Edge Banding", "Laminate", "Plywood"]


def _read(path: Path) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]


def fy_range(start_year: int) -> Tuple[str, str]:
    """Financial year runs April to March: FY 2025-26 = 2025-04-01 .. 2026-03-31."""
    return f"{start_year}-04-01", f"{start_year + 1}-03-31"


def fy_label(start_year: int) -> str:
    return f"FY {start_year}-{str(start_year + 1)[-2:]}"


def current_fy_start(today: Optional[date] = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 4 else today.year - 1


def inr(v: Optional[float]) -> str:
    """Indian digit grouping: 12988400 -> 1,29,88,400."""
    if v is None:
        return "-"
    neg = v < 0
    s = f"{abs(v):.2f}".rstrip("0").rstrip(".")
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        whole = f"{head},{tail}"
    return ("-" if neg else "") + whole + (f".{frac}" if frac else "")


@dataclass
class QueryResult:
    title: str
    sql: str
    params: Tuple[Any, ...]
    columns: List[str]
    rows: List[Tuple]
    notes: List[str] = field(default_factory=list)

    def shown_sql(self) -> str:
        """The SQL with the parameters filled in, exactly as it was run."""
        it = iter(self.params)

        def sub(_):
            v = next(it)
            return f"'{v}'" if isinstance(v, str) else str(v)
        return re.sub(r"\?", sub, self.sql).strip()

    def as_dicts(self) -> List[Dict[str, Any]]:
        return [dict(zip(self.columns, r)) for r in self.rows]


@dataclass
class Answer:
    question: str
    answerable: bool
    summary: str
    results: List[QueryResult] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    plan: Dict[str, Any] = field(default_factory=dict)


class SalesDB:
    def __init__(self, sales_csv: Path = DATA / "sales.csv", dealers_csv: Path = DATA / "dealers.csv"):
        # read-only after loading; check_same_thread=False lets the web server use it (api.py serialises calls)
        self.con = sqlite3.connect(":memory:", check_same_thread=False)
        self.con.execute("""CREATE TABLE sales(doc_no TEXT, doc_date TEXT, doc_type TEXT, dealer_id TEXT,
                            state TEXT, item_code TEXT, category TEXT, qty REAL, unit TEXT, amount_inr REAL)""")
        self.con.execute("""CREATE TABLE dealers(dealer_id TEXT PRIMARY KEY, dealer_name TEXT, city TEXT,
                            state TEXT, status TEXT)""")
        self.con.executemany("INSERT INTO sales VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (r["doc_no"], r["doc_date"], r["doc_type"], r["dealer_id"], r["state"], r["item_code"],
             r["category"], float(r["qty"]), r["unit"], float(r["amount_inr"])) for r in _read(sales_csv)])
        self.con.executemany("INSERT INTO dealers VALUES (?,?,?,?,?)", [
            (r["dealer_id"], r["dealer_name"], r["city"], r["state"], r["status"].lower()) for r in _read(dealers_csv)])
        self.con.execute("""CREATE VIEW net_sales AS
            SELECT s.* FROM sales s
            WHERE s.doc_type IN ('invoice','credit_note')
              AND s.dealer_id IN (SELECT dealer_id FROM dealers)""")
        self.dealers = {r["dealer_id"]: r for r in _read(dealers_csv)}
        self._csv = {"sales": sales_csv, "dealers": dealers_csv, "catalogue": sales_csv.parent / "catalogue.csv"}
        lo, hi = self.con.execute("SELECT MIN(doc_date), MAX(doc_date) FROM sales").fetchone()
        self.data_from, self.data_to = lo, hi

    # ------------------------------------------------- database for LLM-written SQL
    def safe_connection(self, start: Optional[str] = None, end: Optional[str] = None) -> sqlite3.Connection:
        """A SEPARATE in-memory database for queries written by an LLM.  It only contains
        tables where the business rules are already applied - the raw sales table is not
        in it, so a generated query cannot count branch transfers or depot documents as sales.
          net_sales_detail : rows of the net_sales view (invoices + credit notes of real dealers)
                             + fy ('FY 2025-26'), month ('2025-04'), dealer and item names
          branch_transfers : stock moved to own depots (NOT sales)
          dealers, catalogue (list_rate_inr = selling rate, not a cost)
        With start/end (the calendar), the sales and transfer tables only hold rows of that period,
        so a generated query cannot look outside it."""
        start, end = start or "0000-00-00", end or "9999-99-99"
        cat = {r["item_code"]: r for r in _read(self._csv["catalogue"])} if self._csv["catalogue"].exists() else {}
        con = sqlite3.connect(":memory:", check_same_thread=False)

        def fy(d: str) -> str:
            y = int(d[:4])
            return fy_label(y if int(d[5:7]) >= 4 else y - 1)

        con.execute("""CREATE TABLE net_sales_detail(doc_no TEXT, doc_date TEXT, month TEXT, fy TEXT, doc_type TEXT,
                       dealer_id TEXT, dealer_name TEXT, dealer_city TEXT, state TEXT, item_code TEXT, item_name TEXT,
                       category TEXT, qty REAL, unit TEXT, amount_inr REAL)""")
        rows = self.con.execute("""SELECT n.doc_no, n.doc_date, n.doc_type, n.dealer_id, d.dealer_name, d.city, n.state,
                                          n.item_code, n.category, n.qty, n.unit, n.amount_inr
                                   FROM net_sales n JOIN dealers d ON d.dealer_id = n.dealer_id
                                   WHERE n.doc_date BETWEEN ? AND ?""", (start, end)).fetchall()
        con.executemany("INSERT INTO net_sales_detail VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (no, dt, dt[:7], fy(dt), typ, did, dn, city, st, ic, cat.get(ic, {}).get("item_name"), c, q, u, a)
            for no, dt, typ, did, dn, city, st, ic, c, q, u, a in rows])
        con.execute("""CREATE TABLE branch_transfers(doc_no TEXT, doc_date TEXT, month TEXT, fy TEXT, depot_id TEXT,
                       state TEXT, item_code TEXT, item_name TEXT, category TEXT, qty REAL, unit TEXT, amount_inr REAL)""")
        rows = self.con.execute("""SELECT doc_no, doc_date, dealer_id, state, item_code, category, qty, unit, amount_inr
                                   FROM sales WHERE doc_type = 'branch_transfer'
                                     AND doc_date BETWEEN ? AND ?""", (start, end)).fetchall()
        con.executemany("INSERT INTO branch_transfers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
            (no, dt, dt[:7], fy(dt), dep, st, ic, cat.get(ic, {}).get("item_name"), c, q, u, a)
            for no, dt, dep, st, ic, c, q, u, a in rows])
        con.execute("""CREATE TABLE dealers(dealer_id TEXT PRIMARY KEY, dealer_name TEXT, city TEXT, state TEXT,
                       supplying_depot TEXT, status TEXT)""")
        con.executemany("INSERT INTO dealers VALUES (?,?,?,?,?,?)", [
            (r["dealer_id"], r["dealer_name"], r["city"], r["state"], r.get("supplying_depot"), r["status"].lower())
            for r in self.dealers.values()])
        con.execute("""CREATE TABLE catalogue(item_code TEXT PRIMARY KEY, item_name TEXT, category TEXT,
                       thickness_mm REAL, size TEXT, unit TEXT, list_rate_inr REAL, status TEXT)""")
        con.executemany("INSERT INTO catalogue VALUES (?,?,?,?,?,?,?,?)", [
            (r["item_code"], r["item_name"], r["category"], float(r["thickness_mm"]), r["size"], r["unit"],
             float(r["rate_inr"]), r["status"]) for r in cat.values()])
        con.commit()
        return con

    # ---------------------------------------------------------------- core
    def run(self, title: str, sql: str, params: Sequence = (), notes: Optional[List[str]] = None) -> QueryResult:
        cur = self.con.execute(sql, tuple(params))
        cols = [d[0] for d in cur.description]
        return QueryResult(title, sql.strip(), tuple(params), cols, cur.fetchall(), notes or [])

    def excluded_documents(self, start: str, end: str) -> List[QueryResult]:
        """What was left out of 'net sales' in the period, so the user can see it."""
        q1 = self.run("Documents excluded from net sales (not real dealer sales)",
            """SELECT doc_type, dealer_id, COUNT(*) AS docs, ROUND(SUM(amount_inr),2) AS amount_inr
               FROM sales
               WHERE doc_date BETWEEN ? AND ?
                 AND (doc_type = 'branch_transfer' OR dealer_id NOT IN (SELECT dealer_id FROM dealers))
               GROUP BY doc_type, dealer_id ORDER BY doc_type, dealer_id""", (start, end))
        return [q1]

    # ------------------------------------------------------------- queries
    def net_sales_by_category(self, start: str, end: str, category: Optional[str] = None,
                              dealer_id: Optional[str] = None, state: Optional[str] = None) -> QueryResult:
        where, params = ["doc_date BETWEEN ? AND ?"], [start, end]
        for col, val in (("category", category), ("dealer_id", dealer_id), ("state", state)):
            if val:
                where.append(f"{col} = ?")
                params.append(val)
        sql = f"""SELECT category, unit,
       ROUND(SUM(qty), 2)         AS net_qty,
       ROUND(SUM(amount_inr), 2)  AS net_sales_inr,
       ROUND(SUM(CASE WHEN doc_type = 'invoice' THEN amount_inr ELSE 0 END), 2)     AS invoices_inr,
       ROUND(SUM(CASE WHEN doc_type = 'credit_note' THEN amount_inr ELSE 0 END), 2) AS credit_notes_inr
FROM net_sales
WHERE {' AND '.join(where)}
GROUP BY category, unit
ORDER BY category"""
        return self.run("Net sales by category (invoices + credit notes; branch transfers excluded)", sql, params)

    def top_dealers(self, start: str, end: str, n: int = 5, category: Optional[str] = None) -> List[QueryResult]:
        where, params = ["n.doc_date BETWEEN ? AND ?"], [start, end]
        if category:
            where.append("n.category = ?")
            params.append(category)
        sql = f"""SELECT d.dealer_id, d.dealer_name, d.city,
       ROUND(SUM(n.amount_inr), 2) AS net_sales_inr
FROM net_sales n JOIN dealers d ON d.dealer_id = n.dealer_id
WHERE {' AND '.join(where)}
GROUP BY d.dealer_id, d.dealer_name, d.city
ORDER BY net_sales_inr DESC, d.dealer_id
LIMIT ?"""
        top = self.run(f"Top {n} dealers by net sales value (rupees can be added across categories)", sql, params + [n])
        ids = [r[0] for r in top.rows]
        if not ids:
            return [top]
        marks = ",".join("?" * len(ids))
        cat_clause = " AND n.category = ?" if category else ""
        sql2 = f"""SELECT n.dealer_id, n.category, n.unit,
       ROUND(SUM(n.qty), 2) AS net_qty, ROUND(SUM(n.amount_inr), 2) AS net_sales_inr
FROM net_sales n
WHERE n.doc_date BETWEEN ? AND ? AND n.dealer_id IN ({marks}){cat_clause}
GROUP BY n.dealer_id, n.category, n.unit
ORDER BY n.dealer_id, n.category"""
        p2 = [start, end] + ids + ([category] if category else [])
        brk = self.run("Same dealers split by category (quantities are NOT added across categories)", sql2, p2)
        return [top, brk]

    def dealers_not_bought_since(self, since: str) -> QueryResult:
        sql = """SELECT d.dealer_id, d.dealer_name, d.city, d.status AS account_status,
       MAX(CASE WHEN s.doc_type = 'invoice' THEN s.doc_date END) AS last_purchase_date
FROM dealers d LEFT JOIN sales s ON s.dealer_id = d.dealer_id
GROUP BY d.dealer_id, d.dealer_name, d.city, d.status
HAVING last_purchase_date IS NULL OR last_purchase_date < ?
ORDER BY d.dealer_id"""
        return self.run(f"Dealers with no purchase (invoice) on or after {since}", sql, [since],
                        ["A 'purchase' is an invoice. Credit notes and branch transfers are not purchases."])

    def margin(self, category: Optional[str], start: str, end: str) -> Answer:
        cat = category or "Plywood"
        rev = self.net_sales_by_category(start, end, category=cat)
        cols = [r[1] for r in self.con.execute("PRAGMA table_info(sales)")]
        return Answer(
            question="", answerable=False,
            summary=(f"The profit margin on {cat.lower()} CANNOT be calculated from the data provided. "
                     "Margin = (net sales - cost of goods sold) / net sales, and no file contains a cost or "
                     "purchase price: sales.csv has only " + ", ".join(cols) + "; catalogue.csv rate_inr is the "
                     "selling rate. To compute it we need cost per sheet (or per item). "
                     "What we can state is the revenue side, below - no margin figure is made up."),
            results=[rev], notes=["Not calculated: missing input = cost price per item."])

    def net_sales_by(self, group_by: str, start: str, end: str, category: Optional[str] = None,
                     dealer_id: Optional[str] = None, state: Optional[str] = None, limit: int = 50) -> QueryResult:
        """Flexible but safe: group_by is from a whitelist; category+unit are always in the grouping."""
        cols = {"dealer": "dealer_id", "item": "item_code", "state": "state",
                "month": "substr(doc_date,1,7)", "category": None}
        if group_by not in cols:
            raise ValueError(f"unsupported group_by {group_by!r}")
        where, params = ["doc_date BETWEEN ? AND ?"], [start, end]
        for col, val in (("category", category), ("dealer_id", dealer_id), ("state", state)):
            if val:
                where.append(f"{col} = ?")
                params.append(val)
        g = cols[group_by]
        sel = f"{g} AS {group_by}, " if g else ""
        grp = f"{group_by}, " if g else ""
        sql = f"""SELECT {sel}category, unit, ROUND(SUM(qty), 2) AS net_qty, ROUND(SUM(amount_inr), 2) AS net_sales_inr
FROM net_sales
WHERE {' AND '.join(where)}
GROUP BY {grp}category, unit
ORDER BY {group_by if g else 'category'}, net_sales_inr DESC
LIMIT ?"""
        return self.run(f"Net sales by {group_by} and category", sql, params + [limit])
