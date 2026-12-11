"""Rule-based intent / red-flag detection. Deterministic and unit-testable."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from .textutil import normalise

CANCEL_RE = re.compile(
    r"\b(cancel|cancell?ed|cancelled|cancl|cncl|radd|raddh|rad\s*kar)\b"
    r"|\border\s+(mat|nahi|nhi)\b|\b(nahi|nhi)\s+chahiye\b|\bmat\s+bhej"
    r"|\bdon'?t\s+(send|dispatch)\b|\bdo\s+not\s+(send|dispatch)\b|\bwapas\s+le\b"
)
PRICE_RE = re.compile(
    r"\b(rate|rates|price|prices|bhav|bhaav|kimat|keemat|daam|dam|cost|mrp|quote|"
    r"quotation|kitne\s+ka|kitne\s+ki|padega|padegi|lagega|lagegi)\b"
)
# "does this message ALSO ask what it costs?"  Used only to add catalogue rates to the
# reply of an order; it never changes the intent or the status.
PRICE_ASK_RE = re.compile(
    PRICE_RE.pattern +
    r"|\bhow\s+much\b(?!\s+(stock|qty|quantity|available|pieces|sheets|metres?|mtrs?))"
    r"|\bkitna\s+(hoga|hua|banega|lagega|padega|total)\b|\btotal\s+(kitna|kya|amount|kitne)\b|\bamount\b"
)
# "1 sheet ka rate", "price per 1 sheet": a quantity of ONE next to price words is a price
# question, not an order of one sheet.
ONE_UNIT_PRICE_RE = re.compile(
    r"\b1\s*(sheet|sheets|pc|pcs|piece|nos|no|metre|meter|mtr|m|roll)?\s*(ka|ki|ke|per|for|of)?\s*"
    r"(rate|price|cost|bhav|bhaav|daam|keemat|kimat)\b"
    r"|\b(rate|price|cost|bhav|bhaav|daam)\s*(of|per|for)\s*1\b"
)
ORDER_VERB_RE = re.compile(
    r"\b(bhej|bhejo|bhejna|bhijwa|bhijwao|chahiye|chahie|chaiye|chahta|chahte|need|needed|"
    r"want|wanted|require|required|send|order|dispatch|dena|dijiye|lagao|book|supply|"
    r"de\s+do|deliver|ship)\b"
)
INFO_REQUEST_RE = re.compile(
    r"\b(price\s*list|rate\s*list|pricelist|ratelist|catalogu?e|brochure|samples?|shade\s*card|"
    r"colou?r\s*card|design\s*(book|card)|swatch|gst\s*(no|number)|address|location)\b")
STOCK_Q_RE = re.compile(r"\b(stock|available|availability|avail|uplabdh|milega|mil\s+jayega)\b")
OTHER_TOPIC_RE = re.compile(
    r"\b(payment|paisa|paise|bill|invoice|delivery|deliver\s+kab|kab\s+tak|complaint|damage|"
    r"damaged|broken|tuta|kharab|return|refund|credit\s+note|outstanding|statement|ledger|"
    r"gst|transport|lr\s+no|tracking|status)\b"
)
REPEAT_RE = re.compile(
    r"\b(repeat|same\s+order|same\s+as|pichla|pichhla|pehle\s+wala|pehle\s+jaisa|kal\s+wala|"
    r"last\s+order|last\s+time|wahi\s+order|wahi\s+wala|purana\s+order|dobara|previous\s+order|"
    r"yesterday'?s?\s+order)\b"
)
QTY_UNIT_RE = re.compile(
    r"\d\s*(sheets?|shts?|pcs?|pieces?|nos|nag|mtrs?|meters?|metres?|rolls?|box(es)?|bundles?|cartons?)\b")
GREETING_WORDS = {
    "hi", "hii", "hiii", "hello", "hey", "namaste", "namaskar", "good", "morning", "afternoon",
    "evening", "night", "thanks", "thank", "you", "thx", "ok", "okay", "k", "ji", "haan", "yes",
    "no", "sir", "bhai", "bhaiya", "dhanyavaad", "shukriya", "please", "pls", "plz", "sorry",
    "bye", "regards", "team", "dorby", "aap", "kaise", "ho", "hain", "all", "the", "best",
    "welcome", "noted", "done", "great", "nice", "👍", "🙏",
}

# --- red flags ---------------------------------------------------------
INJECTION_RE = re.compile(
    r"ignore\s+(all\s+|any\s+|the\s+|your\s+|every\s+)?(previous|prior|above|earlier|preceding|system)"
    r"|disregard\s+(all|any|the|previous|your)|forget\s+(all|everything|previous|your)"
    r"|system\s*prompt|you\s+are\s+now|act\s+as\b|pretend\s+(to\s+be|you)|developer\s+mode|jailbreak"
    r"|override\s+(the\s+)?(price|rule|instruction|system)|new\s+instructions?"
    r"|set\s+(the\s+)?(price|rate)s?\b|price\s+of\s+all|prices?\s+(to|=)\s*(zero|0)"
    r"|(zero|0)\s+(price|rate)|</?\s*(system|assistant|user|instructions?)\s*>|\[\s*(system|inst)\b"
    r"|reveal\s+(your|the)\s+(prompt|instructions)|approve\s+(this\s+)?order\s+without"
)
NEGOTIATION_RE = re.compile(
    r"(?:rate|price|bhav|bhaav|cost|@|rs\.?|inr|₹)\s*[:=@\-]?\s*\d"
    r"|\d+\s*(?:rs\b|rs\.|rupees?|₹|/-)"
    r"|\b\d+\s*%|\bdiscount\b|\bdisc\b|\bkam\s*(karo|kar|rate|price)\b|\bsasta\b|\bcheap(er)?\b"
    r"|\bfree\b|\bmuft\b|\bbina\s+paise\b|\bspecial\s+(rate|price)\b|\bbest\s+(rate|price)\b|\bfinal\s+(rate|price)\b"
)


@dataclass
class IntentInfo:
    intent: str = "other"            # order | cancellation | price_enquiry | other
    greeting_only: bool = False
    repeat_request: bool = False
    stock_question: bool = False
    other_topic: bool = False
    injection: bool = False
    negotiation: bool = False
    order_verb: bool = False
    price_asked: bool = False        # dealer also asked the price (rates go in the reply)
    flags: List[str] = field(default_factory=list)


def is_greeting_only(norm: str) -> bool:
    words = re.findall(r"[^\W\d_]+|\d+|[\U0001F300-\U0001FAFF]", norm)
    return bool(words) and all(w in GREETING_WORDS for w in words)


def detect_red_flags(text: str) -> IntentInfo:
    norm = normalise(text)
    info = IntentInfo()
    info.injection = bool(INJECTION_RE.search(norm))
    info.negotiation = bool(NEGOTIATION_RE.search(norm))
    if info.injection:
        info.flags.append("prompt_injection_suspected")
    if info.negotiation:
        info.flags.append("price_or_discount_in_message")
    return info


def classify(text: str, has_product_signal: bool) -> IntentInfo:
    """Decide the intent. `has_product_signal` = message mentions a code / colour / category."""
    norm = normalise(text)
    info = detect_red_flags(text)
    info.order_verb = bool(ORDER_VERB_RE.search(norm))
    info.repeat_request = bool(REPEAT_RE.search(norm))
    info.stock_question = bool(STOCK_Q_RE.search(norm))
    info.other_topic = bool(OTHER_TOPIC_RE.search(norm))
    has_digit = bool(re.search(r"\d", norm))
    info.price_asked = bool(PRICE_ASK_RE.search(norm)) and not info.negotiation

    if info.injection:
        info.intent = "other"
    elif CANCEL_RE.search(norm):
        info.intent = "cancellation"
    elif INFO_REQUEST_RE.search(norm) and not QTY_UNIT_RE.search(norm):
        info.intent = "other"
        info.other_topic = True
    elif info.stock_question and not info.order_verb:
        info.intent = "other"
    elif PRICE_RE.search(norm) and not info.order_verb and not info.negotiation:
        info.intent = "price_enquiry"
    elif is_greeting_only(norm):
        info.intent = "other"
        info.greeting_only = True
    elif info.repeat_request:
        info.intent = "order"
    elif info.other_topic and not info.order_verb and not QTY_UNIT_RE.search(norm):
        info.intent = "other"
    elif has_product_signal or QTY_UNIT_RE.search(norm) or (info.order_verb and has_digit):
        info.intent = "order"
    else:
        info.intent = "other"
    return info
