import json
from pathlib import Path

import pytest

from order_agent.guard import Auditor
from order_agent.pipeline import OrderAgent

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def agent():
    return OrderAgent(llm=None, mode="rules")      # deterministic reader: no API key needed


@pytest.fixture(scope="session")
def auditor():
    return Auditor()


@pytest.fixture(scope="session")
def main_messages():
    return json.loads((ROOT / "data" / "test_messages.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def expected():
    return json.loads((ROOT / "expected_answers.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def extra_cases():
    return json.loads((ROOT / "extra_messages.json").read_text(encoding="utf-8"))
