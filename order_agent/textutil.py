"""Text normalisation + language detection for English / Hindi / Hinglish."""

from __future__ import annotations

import re
import unicodedata

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# a few very common Devanagari words -> romanised, so Hindi-script messages still parse
_DEVANAGARI_WORDS = {
    "शीट्स": "sheets", "शीट": "sheet", "नग": "nos", "कैंसल": "cancel", "कैन्सल": "cancel",
    "रद्द": "cancel", "रेट": "rate", "भाव": "bhav", "कीमत": "kimat", "दाम": "daam",
    "भेजो": "bhejo", "भेज": "bhej", "चाहिए": "chahiye", "चाहिये": "chahiye",
    "ऑर्डर": "order", "आर्डर": "order", "और": "aur", "मीटर": "metre",
    "प्लाईवुड": "plywood", "करो": "karo", "कृपया": "please", "नमस्ते": "namaste",
    "धन्यवाद": "dhanyavaad", "क्या": "kya", "है": "hai", "दो": "do", "मुझे": "mujhe",
    "कल": "kal", "वाला": "wala",
}

NUMBER_WORDS = {  # only used when no digit quantity is present
    "ek": 1, "one": 1, "teen": 3, "three": 3, "char": 4, "chaar": 4, "four": 4,
    "paanch": 5, "panch": 5, "five": 5, "chhe": 6, "chah": 6, "six": 6,
    "saat": 7, "seven": 7, "aath": 8, "eight": 8, "nau": 9, "nine": 9,
    "das": 10, "dus": 10, "ten": 10, "gyarah": 11, "barah": 12, "twelve": 12,
    "pandrah": 15, "fifteen": 15, "bees": 20, "twenty": 20, "pachees": 25,
    "tees": 30, "thirty": 30, "chalis": 40, "forty": 40, "pachas": 50, "fifty": 50,
    "sau": 100, "hundred": 100,
}
# "do" (2 / "give") and "two" are deliberately NOT here: "bhej do" must never mean 2.

HINGLISH_MARKERS = {
    "bhai", "bhaiya", "bhej", "bhejo", "bhejna", "bhijwa", "bhijwao", "bheja", "karo",
    "kardo", "chahiye", "chahie", "chaiye", "mujhe", "mereko", "mujhko", "aur", "kya",
    "hai", "hain", "kal", "aaj", "wala", "wali", "wale", "nahi", "nhi", "galti", "ka",
    "ki", "ke", "ko", "dena", "dijiye", "lagao", "jaldi", "turant", "abhi", "kitna",
    "kitne", "kab", "milega", "namaste", "namaskar", "dhanyavaad", "shukriya", "bhav",
    "bhaav", "daam", "kimat", "mat", "tha", "thi", "karna", "kijiye", "kripya", "mera",
    "meri", "hamara", "humara", "aapka", "aapke", "ji",
}


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = t.translate(_DEVANAGARI_DIGITS)
    for hi, rom in sorted(_DEVANAGARI_WORDS.items(), key=lambda kv: -len(kv[0])):
        t = t.replace(hi, f" {rom} ")
    t = t.lower()
    t = t.replace("×", " x ").replace("–", "-").replace("—", "-").replace("’", "'")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)      # 1,000 -> 1000
    t = re.sub(r"\bacro\s*\+", "acro ", t)             # ACRO+ -> acro
    return t


def has_devanagari(text: str) -> bool:
    return bool(re.search(r"[ऀ-ॿ]", text or ""))


def detect_language(text: str) -> str:
    """'hinglish' or 'english' - the language the reply should use."""
    if has_devanagari(text):
        return "hinglish"
    words = set(re.findall(r"[a-z]+", normalise(text)))
    return "hinglish" if words & HINGLISH_MARKERS else "english"
