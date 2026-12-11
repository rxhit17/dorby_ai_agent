"""Reply templates (English / Hinglish).

Replies are built from templates + numbers computed by code. An LLM never writes
a number, a price or a code that reaches the dealer.
ASCII only ("Rs.") so Windows terminals and WhatsApp never choke on symbols.
"""

from __future__ import annotations

from typing import Dict, List

EN, HI = "english", "hinglish"
MAX_OPTIONS = 5


def money(v) -> str:
    v = float(v)
    return f"Rs.{v:,.0f}" if v.is_integer() else f"Rs.{v:,.2f}"


def qty_str(q) -> str:
    return str(int(q)) if float(q).is_integer() else str(q)


def short_src(s: str, n: int = 40) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "..."


def _t(lang: str, en: str, hi: str) -> str:
    return hi if lang == HI else en


def phrase(l: Dict) -> str:
    """'20 x DL 4101 SF' for sheets, '200 m of EB 4101-22' for edge band."""
    if l["unit"] == "metre":
        return f"{qty_str(l['qty'])} m of {l['item_code']}"
    return f"{qty_str(l['qty'])} x {l['item_code']}"


def price_text(lines: List[Dict], lang: str) -> str:
    """Catalogue rates for the order lines, e.g. 'DL 4110 HG Rs.1,550 per sheet, 45 sheets = Rs.69,750
    (31 available = Rs.48,050)'.  Only catalogue rates and our own arithmetic; '' if nothing to price."""
    parts = []
    for l in lines:
        if l.get("qty") is None:
            continue
        unit = "m" if l["unit"] == "metre" else "sheets"
        bit = (f"{l['item_code']} {money(l['rate_inr'])} per {l['unit']}, "
               f"{qty_str(l['qty'])} {unit} = {money(l['qty'] * l['rate_inr'])}")
        if l.get("stock_ok") is False and l.get("free_stock", 0) > 0:
            bit += _t(lang, f" ({l['free_stock']} available = {money(l['free_stock'] * l['rate_inr'])})",
                      f" ({l['free_stock']} available = {money(l['free_stock'] * l['rate_inr'])})")
        parts.append(bit)
    if not parts:
        return ""
    return _t(lang, "Rate as per Dorby price list: ", "Dorby price list ke hisab se rate: ") + "; ".join(parts) + "."


def stock_answer(lines: List[Dict], lang: str) -> str:
    """'DL 4101 SF (Dark Walnut - Suede Finish): available, Rs.1,150 per sheet'.  Only says
    available / out of stock at the dealer's own depot - never a number of another depot."""
    parts = []
    for l in lines:
        ok = (l.get("free_stock") or 0) > 0
        state = _t(lang, "available" if ok else "currently out of stock",
                   "available hai" if ok else "abhi stock mein nahi hai")
        parts.append(f"{l['item_code']} ({l['item_name']}): {state}, {money(l['rate_inr'])} per {l['unit']}")
    return "; ".join(parts) + "." if parts else ""


def greet(lang: str, name: str) -> str:
    return _t(lang, f"Hello {name}!", f"Namaste {name}!")


def options_text(cands: List[Dict], lang: str) -> str:
    parts = [f"{c['item_code']} ({c['item_name']}, {money(c['rate_inr'])}"
             f"{', discontinued' if c.get('status') == 'discontinued' else ''})" for c in cands]
    return " / ".join(parts)


def unresolved_question(u: Dict, lang: str) -> str:
    src = short_src(u.get("label") or u.get("source_text", ""))
    reason = u["reason"]
    cands = u.get("candidates", [])
    if reason == "ambiguous":
        if cands and len(cands) <= MAX_OPTIONS:
            return _t(lang, f"For '{src}', which one do you need: {options_text(cands, lang)}?",
                      f"'{src}' ke liye kaunsa chahiye: {options_text(cands, lang)}?")
        return _t(lang, f"Several products match '{src}'. Please share the exact product code.",
                  f"'{src}' se kai products match ho rahe hain. Kripya exact product code bhejein.")
    if reason == "not_found":
        base = _t(lang, f"'{src}' is not in our catalogue.", f"'{src}' humare catalogue mein nahi mila.")
        if cands:
            return base + _t(lang, f" Closest options: {options_text(cands[:MAX_OPTIONS], lang)}. Please confirm the code.",
                             f" Paas ke options: {options_text(cands[:MAX_OPTIONS], lang)}. Kripya sahi code confirm karein.")
        return base + _t(lang, " Please check the product code and resend.", " Kripya product code check karke dobara bhejein.")
    if reason == "discontinued":
        item = u["item"]
        if cands:
            return _t(lang, f"{item['item_code']} ({item['item_name']}) is discontinued. Available alternative: "
                            f"{options_text(cands, lang)}. Shall we book that instead?",
                      f"{item['item_code']} ({item['item_name']}) discontinued hai. Alternative available: "
                      f"{options_text(cands, lang)}. Kya woh book kar dein?")
        return _t(lang, f"{item['item_code']} ({item['item_name']}) is discontinued and cannot be ordered.",
                  f"{item['item_code']} ({item['item_name']}) discontinued hai, order nahi ho sakta.")
    if reason == "unit_mismatch":
        item = u["item"]
        if item["unit"] == "metre":
            return _t(lang, f"{item['item_code']} is sold per metre (1 roll = 50 m). Please confirm the quantity in metres or rolls.",
                      f"{item['item_code']} metre mein milta hai (1 roll = 50 m). Kripya metre ya roll mein quantity confirm karein.")
        wrote = f"{qty_str(u['qty'])} {u['unit']}" if u.get("qty") is not None and u.get("unit") else src
        return _t(lang, f"{item['item_code']} is sold in sheets (you wrote '{wrote}'). How many sheets do you need?",
                  f"{item['item_code']} sheet mein milta hai (aapne '{wrote}' likha). Kitni sheets chahiye?")
    if reason == "qty_missing":
        item = u["item"]
        return _t(lang, f"How many {item['unit']}s of {item['item_code']} do you need?",
                  f"{item['item_code']} ki kitni {item['unit']} chahiye?")
    if reason == "qty_invalid":
        item = u["item"]
        return _t(lang, f"Please give a whole-number quantity for {item['item_code']} (you wrote {qty_str(u.get('qty', 0))}).",
                  f"{item['item_code']} ke liye poori sankhya mein quantity bhejein (aapne {qty_str(u.get('qty', 0))} likha).")
    if reason == "qty_unclear":
        return _t(lang, f"Please confirm the exact quantity for '{src}' (one product per line).",
                  f"'{src}' ki exact quantity confirm karein (ek line mein ek product).")
    return _t(lang, f"Which product and how many do you need for '{src}'? Please share the code and quantity.",
              f"'{src}' ke liye kaunsa product aur kitni quantity chahiye? Code aur quantity bhejein.")


def compose(status: str, lang: str, dealer_name: str, lines: List[Dict], unresolved: List[Dict],
            flags: List[str], intent: str) -> str:
    g = greet(lang, dealer_name) if dealer_name else _t(lang, "Hello!", "Namaste!")

    if status == "rejected" and dealer_name is None:
        return _t(lang, "Hello! This number is not registered with Dorby, so we cannot take an order here. "
                        "Please contact your Dorby sales representative.",
                  "Namaste! Yeh number Dorby ke records mein registered nahi hai, isliye yahan order nahi ho sakta. "
                  "Kripya apne Dorby sales representative se sampark karein.")
    if status == "on_hold":
        return _t(lang, f"{g} We cannot process new orders on your account right now. Please contact our accounts team; "
                        "we have shared your message with them.",
                  f"{g} Abhi aapke account par naya order process nahi ho sakta. Kripya hamari accounts team se sampark karein; "
                  "aapka message unhe bhej diya gaya hai.")
    if status == "not_an_order" and intent == "price_enquiry":
        rows = "; ".join(f"{l['item_code']} ({l['item_name']}): {money(l['rate_inr'])} per {l['unit']}" for l in lines)
        return _t(lang, f"{g} {rows}. Rates are as per the Dorby price list.",
                  f"{g} {rows}. Rate Dorby price list ke hisab se hai.")
    if status == "not_an_order" and "stock_enquiry" in flags:
        return _t(lang, f"{g} {stock_answer(lines, lang)} Rates are as per the Dorby price list. "
                        "To order, send the product code and quantity.",
                  f"{g} {stock_answer(lines, lang)} Rate Dorby price list ke hisab se hai. "
                  "Order ke liye product code aur quantity bhejein.")
    if status == "not_an_order":
        return _t(lang, f"{g} To place an order, send the product code and quantity (e.g. 'DL 4101 SF 20 sheets').",
                  f"{g} Order ke liye product code aur quantity bhejein (jaise 'DL 4101 SF 20 sheet').")
    if status == "ready":
        if "availability_asked" in flags:
            g += _t(lang, " Yes, all items are available.", " Haan, sab items available hain.")
        rows = "; ".join(f"{phrase(l)} @ {money(l['rate_inr'])}/{l['unit']}" for l in lines)
        total = sum(l["qty"] * l["rate_inr"] for l in lines)
        return _t(lang, f"{g} Your order is noted: {rows}. Total {money(total)}. Our team will confirm it after approval. Thank you!",
                  f"{g} Aapka order note kar liya: {rows}. Total {money(total)}. Team approval ke baad confirm karegi. Dhanyavaad!")
    if status == "short_stock":
        bits = []
        for l in lines:
            if l["stock_ok"]:
                continue
            if l["free_stock"] <= 0:
                bits.append(_t(lang, f"{l['item_code']}: you asked {qty_str(l['qty'])}, currently out of stock",
                               f"{l['item_code']}: aapne {qty_str(l['qty'])} manga, abhi stock mein nahi hai"))
            else:
                bits.append(_t(lang, f"{l['item_code']}: you asked {qty_str(l['qty'])}, only {l['free_stock']} available",
                               f"{l['item_code']}: aapne {qty_str(l['qty'])} manga, abhi sirf {l['free_stock']} available hai"))
        ok = [l for l in lines if l["stock_ok"]]
        okt = ""
        if ok:
            okt = _t(lang, " Rest of your order is available: ", " Baaki order available hai: ") + \
                "; ".join(phrase(l) for l in ok) + "."
        rates = (" " + price_text(lines, lang)) if "price_asked" in flags and price_text(lines, lang) else ""
        return _t(lang, f"{g} Stock update: " + "; ".join(bits) + "." + okt + rates +
                  " Shall we send the available quantity, or wait for full stock?",
                  f"{g} Stock update: " + "; ".join(bits) + "." + okt + rates +
                  " Available quantity bhej dein ya poora stock aane tak ruken?")
    if status in ("needs_clarification", "rejected"):
        qs = " ".join(unresolved_question(u, lang) for u in unresolved) or _t(
            lang, "Please share the product code and quantity.", "Kripya product code aur quantity bhejein.")
        priced = ""
        if intent == "price_enquiry" and lines:
            priced = "; ".join(f"{l['item_code']}: {money(l['rate_inr'])} per {l['unit']}" for l in lines) + ". "
            qs = priced + qs
        if "stock_enquiry" in flags and lines:
            qs = stock_answer(lines, lang) + " " + qs
        short = [l for l in lines if l.get("stock_ok") is False]
        extra = ""
        if short:
            extra = " " + _t(lang, "Also: " + "; ".join(
                f"{l['item_code']} only {l['free_stock']} available" for l in short) + ".",
                "Saath mein: " + "; ".join(f"{l['item_code']} sirf {l['free_stock']} available hai" for l in short) + ".")
        if intent == "order" and "price_asked" in flags and price_text(lines, lang):
            extra += " " + price_text(lines, lang)
        return f"{g} {qs}{extra}"
    # needs_human
    if intent == "cancellation":
        return _t(lang, f"{g} We have noted your cancellation request. Our team will check and confirm it shortly.",
                  f"{g} Aapka cancel request note kar liya hai. Hamari team check karke jaldi confirm karegi.")
    if "price_or_discount_in_message" in flags or "prompt_injection_suspected" in flags:
        return _t(lang, f"{g} Thank you. Prices are always as per the Dorby price list. Your message has been passed to our team.",
                  f"{g} Dhanyavaad. Rate hamesha Dorby price list ke hisab se hi hote hain. Aapka message hamari team ko bhej diya gaya hai.")
    if "repeat_order_request" in flags:
        return _t(lang, f"{g} We will check your previous order and confirm with you shortly.",
                  f"{g} Hum aapka pichla order check karke jaldi aapko confirm karenge.")
    return _t(lang, f"{g} Thank you, your message has been passed to our team. They will get back to you shortly.",
              f"{g} Dhanyavaad, aapka message hamari team ko bhej diya gaya hai. Woh jaldi aapse sampark karenge.")
