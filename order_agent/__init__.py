"""Dorby WhatsApp order agent.

Design rule: the LLM (optional) only *reads* a message. Every decision -
dealer identity, holds, catalogue match, stock, price, status - is plain,
deterministic Python that can be unit-tested.
"""

__all__ = ["process_message", "Store", "get_store"]


def __getattr__(name):  # lazy imports keep individual modules importable on their own
    if name == "process_message":
        from .pipeline import process_message
        return process_message
    if name in ("Store", "get_store"):
        from . import store
        return getattr(store, name)
    raise AttributeError(name)
