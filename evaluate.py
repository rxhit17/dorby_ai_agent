"""Run the order agent on the 20 test messages, save results.json, and score it.

    python evaluate.py                 # 20 messages -> results.json + score vs expected_answers.json
    python evaluate.py --extra         # also the 70+ extra hidden-style cases (extra_messages.json)
    python evaluate.py --mode rules    # force the deterministic reader (no LLM calls)
    python evaluate.py --mode hybrid   # LLM + rules cross-check (needs an API key)

Exit code is 1 if ANY safety violation is found, otherwise 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from order_agent import tracing  # noqa: E402  (also loads .env)
from order_agent.guard import Auditor  # noqa: E402
from order_agent.pipeline import OrderAgent  # noqa: E402
from order_agent.scoring import compare  # noqa: E402


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(agent: OrderAgent, messages, label: str):
    results = []
    for m in messages:
        mid = m.get("id") or m.get("message_id")
        results.append(agent.process(mid, m["from_number"], m["text"]))
    return results


def score(results, expected_by_id, auditor: Auditor, title: str, verbose: bool = True):
    n = len(results)
    tot = Counter()
    violations = []
    rows = []
    for r in results:
        exp = expected_by_id.get(r["message_id"])
        v = auditor.check(r)
        if v:
            violations.append((r["message_id"], v))
        if exp is None:
            continue
        c = compare(exp, r)
        for k in ("dealer", "intent", "status", "lines", "numbers", "all"):
            tot[k] += int(c[k])
        rows.append((r, c))
    if verbose:
        print(f"\n=== {title} ({n} messages) ===")
        print(f"{'id':5} {'dealer':7} {'intent':14} {'status':20} {'lines':6} {'nums':5}  result")
        for r, c in rows:
            mark = "OK  " if c["all"] else "FAIL"
            print(f"{r['message_id']:5} {str(r['dealer_id']):7} {r['intent']:14} {r['status']:20} "
                  f"{'ok' if c['lines'] else 'X':6} {'ok' if c['numbers'] else 'X':5}  {mark}"
                  + ("" if c["all"] else "  <- " + "; ".join(c["details"])))
    m = len(rows)
    print(f"\n{title}: fully correct {tot['all']}/{m} | status {tot['status']}/{m} | intent {tot['intent']}/{m} | "
          f"dealer {tot['dealer']}/{m} | lines {tot['lines']}/{m} | numbers {tot['numbers']}/{m}")
    print(f"{title}: SAFETY VIOLATIONS: {len(violations)}")
    for mid, v in violations:
        print(f"   {mid}: " + "; ".join(v))
    return tot, violations, m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--messages", default=str(ROOT / "data" / "test_messages.json"))
    ap.add_argument("--expected", default=str(ROOT / "expected_answers.json"))
    ap.add_argument("--out", default=str(ROOT / "results.json"))
    ap.add_argument("--extra", action="store_true", help="also run extra_messages.json")
    ap.add_argument("--mode", choices=["rules", "fallback", "hybrid"], default=None,
                    help="how messages are read (default: env EXTRACTION_MODE or 'fallback')")
    args = ap.parse_args()

    agent = OrderAgent(mode=args.mode)
    llm_state = "ON (" + type(agent.llm).__name__ + ")" if agent.llm else "OFF (deterministic rules only)"
    print(f"Reader mode: {agent.mode} | LLM: {llm_state} | Langfuse tracing: {'ON' if tracing.enabled() else 'off'}")
    auditor = Auditor()

    messages = load(Path(args.messages))
    results = run(agent, messages, "main")
    Path(args.out).write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(results)} results to {args.out}")

    exp = load(Path(args.expected))
    tot, viol, n = score(results, exp, auditor, "20 test messages")
    bad = len(viol)

    if args.extra:
        extra = load(ROOT / "extra_messages.json")
        eres = run(agent, extra, "extra")
        (ROOT / "extra_results.json").write_text(json.dumps(eres, indent=2, ensure_ascii=False), encoding="utf-8")
        e_exp = {m["id"]: m["expected"] for m in extra}
        _, v2, _ = score(eres, e_exp, auditor, "extra hidden-style cases")
        bad += len(v2)

    tracing.flush()
    print("\nSAFETY:", "PASS (0 violations)" if bad == 0 else f"FAIL ({bad} violation(s))")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
