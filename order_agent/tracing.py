"""Optional Langfuse tracing. If keys are missing or the SDK is not installed, every
helper here is a harmless no-op, so `python evaluate.py` always runs."""

from __future__ import annotations

import os
from typing import Callable, List

try:  # load .env if python-dotenv is available
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # pragma: no cover
    pass


def enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")) \
        and os.getenv("LANGFUSE_DISABLED", "").lower() not in ("1", "true", "yes")


def traced(name: str) -> Callable:
    """Decorator: wrap a function in a Langfuse span when tracing is on."""
    def deco(fn):
        if not enabled():
            return fn
        try:
            from langfuse import observe
            return observe(name=name)(fn)
        except Exception:
            return fn
    return deco


def langchain_callbacks() -> List:
    """Callback handlers to pass to LangChain calls (token usage + cost show up in Langfuse)."""
    if not enabled():
        return []
    try:
        from langfuse.langchain import CallbackHandler
        return [CallbackHandler()]
    except Exception:
        return []


def flush() -> None:
    if not enabled():
        return
    try:
        from langfuse import get_client
        get_client().flush()
    except Exception:
        pass
