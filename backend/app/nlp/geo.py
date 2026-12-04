"""Rule-based mention of Uttarakhand districts in text (English + Devanagari).

What this is: a gazetteer lookup. It finds which district a post *names*; it does not know where the event happened
(a Delhi article about the Char Dham yatra mentions Haridwar). It is therefore stored as `mentioned_district_id`,
separate from the source's configured district, and always shown with the matched term.

Rules: if the text names exactly one district (by district name or a listed town/landmark) it is returned; if it names
several different districts, or none, the result is None. The system never guesses.

The term list is a hand-written starting point that has NOT been reviewed by a local expert or validated on labelled
data. Ambiguous names (e.g. a bare "Srinagar", which is also in J&K) are deliberately left out. Review before relying on it.
"""
import re
import unicodedata

# district code -> terms (lower-case Latin, and Devanagari). Codes match the seeded districts table.
GAZETTEER: dict[str, list[str]] = {
    "ALM": ["almora", "ranikhet", "अल्मोड़ा", "रानीखेत"],
    "BAG": ["bageshwar", "kausani", "बागेश्वर", "कौसानी"],
    "CHM": ["chamoli", "joshimath", "gopeshwar", "चमोली", "जोशीमठ", "गोपेश्वर"],
    "CHP": ["champawat", "tanakpur", "lohaghat", "चंपावत", "चम्पावत", "टनकपुर", "लोहाघाट"],
    "DDN": ["dehradun", "dehra dun", "rishikesh", "mussoorie", "doiwala", "देहरादून", "ऋषिकेश", "मसूरी"],
    "HRD": ["haridwar", "roorkee", "laksar", "हरिद्वार", "रुड़की", "लक्सर"],
    "NTL": ["nainital", "haldwani", "bhimtal", "kaladhungi", "नैनीताल", "हल्द्वानी", "भीमताल"],
    "PAU": ["pauri garhwal", "pauri", "kotdwar", "lansdowne", "पौड़ी", "कोटद्वार"],
    "PTH": ["pithoragarh", "dharchula", "munsiyari", "पिथौरागढ़", "धारचूला", "मुनस्यारी"],
    "RDP": ["rudraprayag", "kedarnath", "ukhimath", "रुद्रप्रयाग", "केदारनाथ", "ऊखीमठ"],
    "TEH": ["tehri garhwal", "new tehri", "tehri", "devprayag", "टिहरी", "देवप्रयाग"],
    "USN": ["udham singh nagar", "rudrapur", "kashipur", "kichha", "रुद्रपुर", "काशीपुर", "ऊधम सिंह नगर", "उधम सिंह नगर"],
    "UTK": ["uttarkashi", "gangotri", "yamunotri", "barkot", "उत्तरकाशी", "गंगोत्री", "यमुनोत्री"],
}


def _norm(s: str) -> str:
    # NFD makes precomposed and decomposed nukta forms (e.g. ड़) compare equal.
    return unicodedata.normalize("NFD", s).lower()


def _compile() -> list[tuple[str, str, re.Pattern]]:
    out = []
    for code, terms in GAZETTEER.items():
        for t in terms:
            n = _norm(t)
            if n.isascii():
                pat = re.compile(rf"(?<![a-z]){re.escape(n)}(?![a-z])")  # whole word
            else:
                pat = re.compile(re.escape(n))  # Devanagari has no \b; suffixes (e.g. "में") follow the name
            out.append((code, t, pat))
    return out


_PATTERNS = _compile()


def detect_district(text: str) -> tuple[str, str] | None:
    """Return (district_code, matched_term) if exactly one district is named, else None."""
    n = _norm(text)
    hits: dict[str, str] = {}
    for code, term, pat in _PATTERNS:
        if code not in hits and pat.search(n):
            hits[code] = term
    if len(hits) != 1:
        return None
    code, term = next(iter(hits.items()))
    return code, term
