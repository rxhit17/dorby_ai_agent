"""Web page + JSON API (optional deps: skipped when FastAPI is not installed). No LLM, no keys."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from order_agent.pipeline import OrderAgent  # noqa: E402


@pytest.fixture(scope="module")
def client(monkeypatch_module):
    agent = OrderAgent(mode="rules")
    monkeypatch_module.setattr(api, "process_message",
                               lambda mid, num, text: agent.process(mid, num, text))
    return TestClient(api.app)


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "Order agent" in r.text and "Sales Q&amp;A" in r.text


def test_dealers_and_samples(client):
    dealers = client.get("/api/dealers").json()
    assert len(dealers) == 12 and all(d["phone"].startswith("+91") for d in dealers)
    assert len(client.get("/api/samples").json()) == 20


def test_message_uses_the_pipeline(client):
    r = client.post("/message", json={"from_number": "+919800000004", "text": "4130 gloss 15 nos urgent"}).json()
    assert r["status"] == "ready" and r["lines"][0]["item_code"] == "DL 4130 HG"
    unknown = client.post("/message", json={"from_number": "+919811112222", "text": "Mujhe 4101 chahiye"}).json()
    assert unknown["status"] == "rejected" and unknown["lines"] == []


def test_ask_returns_sql_and_rows(client):
    a = client.post("/api/ask", json={"question": "Top 5 dealers by net sales value in FY 2025-26."}).json()
    assert a["answerable"] and a["results"][0]["sql"].lstrip().upper().startswith("SELECT")
    assert len(a["results"][0]["rows"]) == 5
    m = client.post("/api/ask", json={"question": "What is our profit margin on plywood?"}).json()
    assert m["answerable"] is False  # no cost data: must not invent a margin


def test_ask_with_calendar_period(client):
    r = client.get("/api/sales/range").json()
    assert r == {"from": "2025-04-01", "to": "2026-11-30"}
    a = client.post("/api/ask", json={"question": "net sales by category",
                                      "start_date": "2026-04-01", "end_date": "2026-11-30"}).json()
    assert a["answerable"] and "BETWEEN '2026-04-01' AND '2026-11-30'" in a["results"][0]["sql"]
    bad = client.post("/api/ask", json={"question": "net sales", "start_date": "2026-05-01",
                                        "end_date": "2026-04-01"}).json()
    assert bad["answerable"] is False and bad["results"] == []
