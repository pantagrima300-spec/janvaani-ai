"""Keyword rules that SUGGEST which department an issue concerns.

A suggestion is only a starting point: it is stored separately from the confirmed department, shown with the keywords
that triggered it, and a Section Officer or above confirms or changes it. Keywords are an unreviewed starting list.
The department names themselves are seeded as editable data (see migration 0006); confirm them with the department.
"""
import re
import unicodedata

# department code -> keywords (lower-case Latin whole-word/prefix, and Devanagari substrings)
RULES: dict[str, list[str]] = {
    "WATER": ["drinking water", "water supply", "pipeline", "tanker", "jal sansthan", "jal nigam", "पेयजल", "पानी की आपूर्ति", "पाइपलाइन", "जल संस्थान"],
    "POWER": ["electricity", "power cut", "power outage", "transformer", "upcl", "बिजली", "विद्युत", "ट्रांसफार्मर"],
    "ROADS": ["road", "pothole", "landslide", "bridge", "highway", "pwd", "सड़क", "भूस्खलन", "पुल", "राजमार्ग", "गड्ढे"],
    "HEALTH": ["hospital", "doctor", "ambulance", "medicine", "dengue", "health centre", "अस्पताल", "डॉक्टर", "एम्बुलेंस", "दवा", "डेंगू"],
    "DISASTER": ["flood", "cloudburst", "earthquake", "rescue", "relief camp", "sdrf", "बाढ़", "बादल फटा", "भूकंप", "राहत", "आपदा"],
    "EDU": ["school", "teacher", "scholarship", "college", "स्कूल", "शिक्षक", "छात्रवृत्ति", "विद्यालय"],
    "TRANSPORT": ["bus service", "roadways", "taxi", "traffic", "रोडवेज", "बस सेवा", "यातायात"],
    "TOURISM": ["char dham", "yatra", "pilgrim", "tourist", "चारधाम", "यात्रा", "तीर्थयात्री", "पर्यटक"],
}


def _norm(s: str) -> str:
    return unicodedata.normalize("NFD", s).lower()


_COMPILED = {
    code: [(k, re.compile(rf"(?<![a-z]){re.escape(_norm(k))}" if _norm(k).isascii() else re.escape(_norm(k)))) for k in kws]
    for code, kws in RULES.items()
}


def suggest_department(texts: list[str]) -> tuple[str, list[str]] | None:
    """Return (department_code, matched keywords) for the department with the most distinct keyword hits.

    Needs at least 2 distinct keyword hits in total, and a strict lead over the runner-up; otherwise None (no guess).
    """
    blob = _norm(" \n ".join(texts))
    scored: list[tuple[int, str, list[str]]] = []
    for code, pats in _COMPILED.items():
        hit = [k for k, p in pats if p.search(blob)]
        if hit:
            scored.append((len(hit), code, hit))
    if not scored:
        return None
    scored.sort(key=lambda x: (-x[0], x[1]))
    top = scored[0]
    if top[0] < 2 or (len(scored) > 1 and scored[1][0] == top[0]):
        return None
    return top[1], top[2]
