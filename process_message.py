"""Process ONE WhatsApp message from the command line and print the JSON.

    python process_message.py --from +919800000004 --text "4130 gloss 15 nos urgent"
"""

from __future__ import annotations

import argparse
import json
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from order_agent.pipeline import process_message  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="from_number", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--id", default="CLI")
    a = ap.parse_args()
    print(json.dumps(process_message(a.id, a.from_number, a.text), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
