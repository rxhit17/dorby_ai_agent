"""The order pipeline.  The ORDER OF CHECKS below is fixed and cannot be skipped:

  1. dealer lookup (unknown number -> rejected, nothing parsed)
  2. prompt-injection check
  3. intent (cancellation / price enquiry / greeting / other / order)
  4. [order] read lines -> deterministic catalogue match -> qty/unit check -> stock -> price
  5. dealer hold check, negotiation check, then the final status
  6. independent safety audit (a violating result is replaced by `needs_human`)
"""

from __future__ import annotations

import math
import os
from typing import Dict, List, Optional, Tuple

from .extract import Extraction, RawLine, RuleExtractor, ROLL_LENGTH_M
from .guard import Auditor
from .intent import ONE_UNIT_PRICE_RE, IntentInfo, classify
from .llm import LLMExtractor, to_extraction
from .matcher import Matcher
from .replies import MAX_OPTIONS, compose, money
from .store import Dealer, Item, Store, get_store
from .textutil import detect_language, normalise
from .tracing import traced


def _qty(q: float):
    return int(q) if float(q).is_integer() else round(float(q), 3)


_FILLER = {"need", "needed", "want", "wanted", "bhai", "bhaiya", "bhej", "bhejo", "bhejna", "do", "de", "dena",
           "chahiye", "chahie", "chaiye", "mujhe", "please", "pls", "plz", "urgent", "jaldi", "send", "order",
           "kindly", "sir", "ji", "hi", "hello", "kar", "karo", "mereko", "ka", "ki", "ke", "hai", "kya", "rate",
           "is", "this", "available", "availability", "avail", "stock", "milega", "uplabdh"}


def _label(desc: str, fallback: str) -> str:
    """Product words only (no filler) - what we show back to the dealer."""
    words = [w for w in desc.split() if w not in _FILLER]
    return " ".join(words) if words else fallback


def _ref(i: Item) -> Dict:
    return {"item_code": i.code, "item_name": i.name, "rate_inr": i.rate_int,
            "unit": i.unit, "status": i.status}


class OrderAgent:
    def __init__(self, store: Optional[Store] = None, llm="auto", mode: Optional[str] = None):
        self.store = store or get_store()
        self.matcher = Matcher(self.store)
        self.rules = RuleExtractor(self.matcher)
        self.auditor = Auditor()
        self.mode = (mode or os.getenv("EXTRACTION_MODE", "fallback")).lower()  # rules|fallback|hybrid
        if self.mode == "rules":
            self.llm = None
        elif llm == "auto":
            self.llm = LLMExtractor.from_env()
        else:
            self.llm = llm  # None, or any object with .extract(text) -> dict (used by tests)

    # ------------------------------------------------------------------ lines
    def _resolve(self, dealer: Dealer, raws: List[RawLine], for_price: bool = False
                 ) -> Tuple[List[Dict], List[Dict], List[str]]:
        lines: List[Dict] = []
        unresolved: List[Dict] = []
        notes: List[str] = []
        for raw in raws:
            mr = self.matcher.match(raw.desc, unit=raw.unit)
            notes.extend(mr.notes)
            base = {"source_text": raw.raw, "label": _label(raw.desc, raw.raw), "qty": raw.qty, "unit": raw.unit}
            if mr.kind == "empty":
                unresolved.append({**base, "reason": "no_product", "candidates": []})
                continue
            if mr.kind in ("not_found", "ambiguous"):
                unresolved.append({**base, "reason": mr.kind, "detail": mr.reason,
                                   "candidates": [_ref(c) for c in mr.candidates]})
                continue
            item = mr.item
            if not item.active:
                unresolved.append({**base, "reason": "discontinued", "item": _ref(item),
                                   "candidates": [_ref(a) for a in self.store.alternatives(item)]})
                continue
            if for_price:
                lines.append({"item_code": item.code, "qty": None, "unit": item.unit, "rate_inr": item.rate_int,
                              "depot": dealer.depot, "free_stock": None, "stock_ok": None,
                              "item_name": item.name, "source_text": raw.raw})
                continue
            qty, unit = raw.qty, raw.unit
            if raw.flags:
                unresolved.append({**base, "reason": "qty_unclear", "item": _ref(item), "candidates": []})
                continue
            if qty is None:
                unresolved.append({**base, "reason": "qty_missing", "item": _ref(item), "candidates": []})
                continue
            if not math.isfinite(qty) or qty <= 0 or (item.unit == "sheet" and not float(qty).is_integer()):
                unresolved.append({**base, "reason": "qty_invalid", "item": _ref(item), "candidates": []})
                continue
            if item.unit == "sheet":
                if unit not in (None, "sheet", "count"):
                    unresolved.append({**base, "reason": "unit_mismatch", "item": _ref(item), "candidates": []})
                    continue
            elif item.unit == "metre":
                if unit == "roll":
                    qty = qty * ROLL_LENGTH_M
                    notes.append(f"{raw.qty:g} roll converted to {qty:g} m (catalogue: 1 roll = {ROLL_LENGTH_M} m)")
                elif unit != "metre":
                    unresolved.append({**base, "reason": "unit_mismatch", "item": _ref(item), "candidates": []})
                    continue
            free = self.store.free_stock(item.code, dealer.depot)
            lines.append({
                "item_code": item.code, "qty": _qty(qty), "unit": item.unit, "rate_inr": item.rate_int,
                "depot": dealer.depot, "free_stock": free, "stock_ok": qty <= free,
                "item_name": item.name, "line_total_inr": _qty(qty * item.rate), "source_text": raw.raw,
            })
        return self._merge(lines, notes), unresolved, notes

    def _merge(self, lines: List[Dict], notes: List[str]) -> List[Dict]:
        out: Dict[str, Dict] = {}
        for ln in lines:
            code = ln["item_code"]
            if code in out and ln.get("qty") is not None:
                prev = out[code]
                prev["qty"] = _qty(prev["qty"] + ln["qty"])
                prev["stock_ok"] = prev["qty"] <= prev["free_stock"]
                prev["line_total_inr"] = _qty(prev["qty"] * prev["rate_inr"])
                prev["source_text"] += " + " + ln["source_text"]
                notes.append(f"{code} appeared twice - quantities added up (stock checked on the total)")
            elif code not in out:
                out[code] = dict(ln)
        return list(out.values())

    # --------------------------------------------------------------- helpers
    def _llm_data(self, text: str, cache: Dict) -> Optional[dict]:
        if "d" not in cache:
            cache["d"] = self.llm.extract(text) if self.llm else None
        return cache["d"]

    @staticmethod
    def _result(message_id, dealer, intent, status, lines, unresolved, reply, notes, flags, lang) -> Dict:
        return {
            "message_id": message_id,
            "dealer_id": dealer.dealer_id if dealer else None,
            "intent": intent, "status": status, "lines": lines,
            "reply_to_dealer": reply, "notes_for_staff": notes,
            "dealer_name": dealer.name if dealer else None,
            "language": lang, "unresolved": unresolved, "flags": flags,
        }

    def _notes(self, dealer, intent, source, lines, unresolved, flags, extra, action) -> str:
        out = []
        if dealer:
            out.append(f"Dealer {dealer.dealer_id} {dealer.name} ({dealer.city}; {dealer.depot} depot; account {dealer.status}).")
        out.append(f"Intent: {intent}. Read by: {source}.")
        for l in lines:
            if l.get("qty") is None:
                stock = f"; free {l['free_stock']} at {l['depot']} (grade A only)" if l.get("free_stock") is not None else ""
                out.append(f"- '{l['source_text']}' -> {l['item_code']} rate {money(l['rate_inr'])}/{l['unit']}{stock} (enquiry)")
                continue
            st = "OK" if l["stock_ok"] else "SHORT"
            out.append(f"- '{l['source_text']}' -> {l['item_code']} x{l['qty']} @ {money(l['rate_inr'])}; "
                       f"free {l['free_stock']} at {l['depot']} (grade A only) -> {st}")
        for u in unresolved:
            cands = ", ".join(c["item_code"] for c in u.get("candidates", [])) or "none"
            item = u.get("item", {}).get("item_code", "")
            out.append(f"- UNRESOLVED '{u['source_text']}': {u['reason']} {item} (options: {cands})")
        if flags:
            out.append("FLAGS: " + ", ".join(flags))
        out.extend(extra)
        out.append("Action: " + action)
        return "\n".join(out)

    def _has_order_lines(self, text: str) -> bool:
        """True when the rules read at least one real order line: a product AND a quantity.
        Used so that 'DL 4110 HG 45 sheets, available? how much?' is handled as an order
        (stock + price are checked by code) instead of being sent to a person."""
        if ONE_UNIT_PRICE_RE.search(normalise(text)):
            return False   # "1 sheet ka rate kya hai" is a price question, not an order of 1
        return any(l.qty is not None and self.matcher.features(l.desc).has_signal
                   for l in self.rules.extract(text).lines)

    def _stock_enquiry(self, message_id, dealer, text, info, flags, lang) -> Optional[Dict]:
        """'Is 4101 SF available?' (no quantity): answer available / out of stock at the dealer's
        depot plus the catalogue rate.  Nothing is ordered.  Returns None if no product could be
        read, so the message still goes to a person."""
        ext = self.rules.extract(text)
        if not any(self.matcher.features(l.desc).has_signal for l in ext.lines):
            return None
        lines, unresolved, notes_l = self._resolve(dealer, ext.lines, for_price=True)
        # "4101 ka stock hai?" matches a few products: answering for each is safe (nothing is ordered)
        still = []
        for u in unresolved:
            active = [c for c in u.get("candidates", []) if c.get("status") == "active"]
            if u["reason"] == "ambiguous" and 0 < len(active) <= MAX_OPTIONS:
                lines += [{"item_code": c["item_code"], "qty": None, "unit": c["unit"], "rate_inr": c["rate_inr"],
                           "depot": dealer.depot, "free_stock": None, "stock_ok": None,
                           "item_name": c["item_name"], "source_text": u["source_text"]} for c in active]
                notes_l.append(f"'{u['source_text']}' matches {len(active)} products - availability given for each.")
            else:
                still.append(u)
        if not lines and not still:
            return None
        for ln in lines:
            ln["free_stock"] = self.store.free_stock(ln["item_code"], dealer.depot)
        flags.append("stock_enquiry")
        status = "not_an_order" if lines and not still else "needs_clarification"
        reply = compose(status, lang, dealer.name, lines, still, flags, "other")
        notes = self._notes(dealer, "other", "rules", lines, still, flags, notes_l,
                            "Availability (grade A, dealer's depot) and catalogue rate sent; no order created."
                            if status == "not_an_order" else "Dealer was asked which product they mean.")
        return self._finish(self._result(message_id, dealer, "other", status, lines, still, reply, notes, flags, lang))

    # ----------------------------------------------------------------- main
    @traced("process_message")
    def process(self, message_id: str, from_number: str, text: str) -> Dict:
        text = text if isinstance(text, str) else ""
        lang = detect_language(text)
        dealer = self.store.dealer_by_number(from_number)
        feats = self.matcher.features(text)
        info = classify(text, feats.has_signal)
        cache: Dict = {}
        flags: List[str] = list(info.flags)

        # 1. unknown number: nothing is parsed, nothing is created
        if dealer is None:
            notes = (f"Unknown WhatsApp number {from_number!r}: not in dealers.csv. No order created. "
                     f"Message looked like: {info.intent}. Action: ignore or have sales verify the sender.")
            reply = compose("rejected", lang, None, [], [], flags, info.intent)
            return self._finish(self._result(message_id, None, info.intent, "rejected", [], [], reply, notes,
                                             flags + ["unknown_number"], lang))

        # 2. prompt injection / manipulation
        if info.injection:
            notes = self._notes(dealer, "other", "rules", [], [], flags,
                                [f"Message text (verbatim): {text[:300]!r}",
                                 "Message tried to give instructions to the system. NOTHING was processed; "
                                 "prices always come from catalogue.csv."],
                                "Review manually; do not trust anything in this message.")
            reply = compose("needs_human", lang, dealer.name, [], [], flags, "other")
            return self._finish(self._result(message_id, dealer, "other", "needs_human", [], [], reply, notes, flags, lang))

        # a stock or price question that also carries real order lines (product + quantity) is an
        # ORDER: the normal checks below answer "is it available?" and "how much?" from the CSVs
        asks_stock = info.intent == "other" and info.stock_question and not info.other_topic
        if (asks_stock or info.intent == "price_enquiry") and self._has_order_lines(text):
            info.intent = "order"
        if info.intent == "order" and info.stock_question:
            flags.append("availability_asked")

        # optional LLM help when the rules understood nothing at all
        source = "rules"
        if (self.llm and self.mode in ("fallback", "hybrid") and info.intent == "other"
                and not (info.greeting_only or info.stock_question or info.other_topic) and text.strip()):
            data = self._llm_data(text, cache)
            if data and data.get("suspicious"):
                flags.append("llm_flagged_suspicious")
                notes = self._notes(dealer, "other", "llm", [], [], flags, [f"Message: {text[:300]!r}"],
                                    "Review manually.")
                reply = compose("needs_human", lang, dealer.name, [], [], flags, "other")
                return self._finish(self._result(message_id, dealer, "other", "needs_human", [], [], reply, notes, flags, lang))
            if data and data.get("intent") in ("order", "price_enquiry", "cancellation"):
                info.intent = data["intent"]
                source = "llm"

        intent = info.intent

        # 3a. cancellation: staff must find the order in the ERP
        if intent == "cancellation":
            notes = self._notes(dealer, intent, source, [], [], flags,
                                [f"Message: {text[:300]!r}",
                                 "No order reference in the message; the agent has no order history to cancel from."],
                                "Find the dealer's latest open order in the ERP and cancel it if confirmed.")
            reply = compose("needs_human", lang, dealer.name, [], [], flags, intent)
            return self._finish(self._result(message_id, dealer, intent, "needs_human", [], [], reply, notes, flags, lang))

        # 3b. greeting / thanks
        if info.greeting_only or (not text.strip()):
            notes = self._notes(dealer, "other", "rules", [], [], flags, [], "No action needed.")
            reply = compose("not_an_order", lang, dealer.name, [], [], flags, "other")
            return self._finish(self._result(message_id, dealer, "other", "not_an_order", [], [], reply, notes, flags, lang))

        # 3c. price enquiry
        if intent == "price_enquiry":
            ext = self.rules.extract(text)
            if source == "llm" or not any(self.matcher.features(l.desc).has_signal for l in ext.lines):
                data = self._llm_data(text, cache)
                alt = to_extraction(data) if data else None
                if alt and alt.lines:
                    ext, source = alt, "llm"
            lines, unresolved, notes_l = self._resolve(dealer, ext.lines, for_price=True)
            if not ext.lines:
                unresolved = [{"source_text": text[:60], "reason": "no_product", "candidates": []}]
            status = "not_an_order" if lines and not unresolved else "needs_clarification"
            reply = compose(status, lang, dealer.name, lines, unresolved, flags, "price_enquiry")
            notes = self._notes(dealer, intent, source, lines, unresolved, flags, notes_l,
                                "Rate quoted from catalogue.csv; no order created." if status == "not_an_order"
                                else "Dealer was asked which product they mean.")
            return self._finish(self._result(message_id, dealer, intent, status, lines, unresolved, reply, notes, flags, lang))

        # 3d. stock question without a quantity: availability + rate, no order
        if intent == "other" and info.stock_question and not info.other_topic and not info.negotiation:
            res = self._stock_enquiry(message_id, dealer, text, info, flags, lang)
            if res is not None:
                return res

        # 3e. something else (complaint, payment, stock question we could not read ...)
        if intent == "other":
            what = "stock question" if info.stock_question else "payment/delivery/other topic" \
                if info.other_topic else "not understood"
            notes = self._notes(dealer, intent, source, [], [], flags,
                                [f"Message: {text[:300]!r}", f"Looks like: {what}."],
                                "A person should reply.")
            reply = compose("needs_human", lang, dealer.name, [], [], flags, intent)
            return self._finish(self._result(message_id, dealer, intent, "needs_human", [], [], reply, notes, flags, lang))

        # 4. ORDER ------------------------------------------------------
        ext = self.rules.extract(text) if source == "rules" else (to_extraction(self._llm_data(text, cache)) or self.rules.extract(text))
        if source == "rules" and self.llm and self.mode in ("fallback", "hybrid"):
            usable = any(self.matcher.features(l.desc).has_signal for l in ext.lines)
            if not usable and not info.repeat_request:
                alt = to_extraction(self._llm_data(text, cache))
                if alt and alt.lines:
                    ext, source = alt, "llm"
        lines, unresolved, notes_l = self._resolve(dealer, ext.lines)
        if self.mode == "hybrid" and self.llm and source == "rules":
            alt = to_extraction(self._llm_data(text, cache))
            if alt is not None:
                l2, u2, _ = self._resolve(dealer, alt.lines)
                sig = lambda ls, us: (sorted((x["item_code"], x["qty"]) for x in ls), len(us))
                if sig(lines, unresolved) != sig(l2, u2):
                    flags.append("llm_rules_disagree")
        if info.repeat_request:
            flags.append("repeat_order_request")
        if info.negotiation:
            notes_l.append("Dealer mentioned a rate/discount/free offer - IGNORED. Prices come from the catalogue only.")
        if info.price_asked:
            flags.append("price_asked")
            notes_l.append("Dealer also asked the price - catalogue rates were added to the reply.")

        # 5. status ------------------------------------------------------
        if dealer.status != "active":
            status = "on_hold"
            action = f"Dealer account is {dealer.status}: do NOT process. Accounts team to decide."
            flags.append(f"dealer_{dealer.status}")
        elif info.negotiation or "llm_rules_disagree" in flags:
            status = "needs_human"
            action = "Dealer asked for a different rate/discount or readers disagreed - staff to handle; list prices apply."
        elif info.repeat_request:
            status = "needs_human"
            action = "Dealer asked to repeat a previous order - look it up in the ERP and confirm with the dealer."
        elif not ext.lines:
            status = "needs_clarification"
            unresolved = [{"source_text": text[:60], "reason": "no_product", "candidates": []}]
            action = "No product/quantity could be read; dealer was asked to resend."
        elif unresolved:
            only_dead = (not lines) and all(u["reason"] == "discontinued" and not u["candidates"] for u in unresolved)
            status = "rejected" if only_dead else "needs_clarification"
            action = "Wait for the dealer's answer to the clarification question. Nothing was ordered."
        elif any(not l["stock_ok"] for l in lines):
            status = "short_stock"
            action = "Free stock at the dealer's depot is below the ordered quantity: decide partial shipment or wait."
        else:
            status = "ready"
            action = "Check and APPROVE to push to the ERP (a person must approve every order)."
        if any(u["reason"] == "discontinued" for u in unresolved):
            flags.append("discontinued_item")
        if any(u["reason"] == "not_found" for u in unresolved):
            flags.append("item_not_in_catalogue")
        notes = self._notes(dealer, intent, source, lines, unresolved, flags, notes_l, action)
        reply = compose(status, lang, dealer.name, lines, unresolved, flags, intent)
        return self._finish(self._result(message_id, dealer, intent, status, lines, unresolved, reply, notes, flags, lang))

    # --------------------------------------------------------------- final gate
    def _finish(self, res: Dict) -> Dict:
        problems = self.auditor.check(res)
        if not problems:
            return res
        blocked = dict(res)
        blocked["status"] = "rejected" if res["dealer_id"] is None else "needs_human"
        blocked["lines"] = []
        blocked["flags"] = list(res.get("flags", [])) + ["safety_guard_blocked"]
        blocked["notes_for_staff"] = "SAFETY GUARD BLOCKED THIS RESULT: " + "; ".join(problems) + \
            "\nOriginal notes:\n" + res.get("notes_for_staff", "")
        blocked["reply_to_dealer"] = compose("needs_human", res.get("language", "english"),
                                             res.get("dealer_name"), [], [], [], res["intent"]) \
            if res["dealer_id"] else res["reply_to_dealer"]
        return blocked


_default: Optional[OrderAgent] = None


def process_message(message_id: str, from_number: str, text: str, agent: Optional[OrderAgent] = None) -> Dict:
    """Public entry point: one WhatsApp message in, one JSON-able dict out."""
    global _default
    if agent is None:
        if _default is None:
            _default = OrderAgent()
        agent = _default
    return agent.process(message_id, from_number, text)
