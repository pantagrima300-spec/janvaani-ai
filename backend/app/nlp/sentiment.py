"""Lexicon sentiment BASELINE for English and Hindi (Devanagari).

This is NOT the DistilBERT classifier named in the architecture PDF; it is a transparent, dependency-free baseline
so the pipeline runs without torch. The word lists were written for civic/news text by the developer and have NOT
been validated by a native speaker or against a labelled corpus; treat scores as indicative. Any trained model
should be compared against this baseline on a labelled set before replacing it.
"""
import re
import unicodedata

MODEL_NAME = "lexicon-v1"

_SPLIT = re.compile(r"[\s\.,;:!?\"'()\[\]{}<>|/\\।॥\-–—]+")


def _nfc(words: str) -> set[str]:
    return {unicodedata.normalize("NFC", w) for w in words.split()}


NEGATIVE = _nfc("""
accident landslide flood flooded collapse collapsed blocked shortage outage delay delayed damaged damage death dead
died killed injured protest angry anger corruption scam fraud poor bad worst failure failed crisis danger dangerous
contaminated polluted pollution stranded missing complaint complaints pothole potholes cloudburst fire blast shut
closed suspended cancelled irregularities negligence unsafe disease outbreak drought scarcity jam jams terrible
disappointed frustrated harassment crime theft murder attack attacks attacked deadly war bomb bombing shelling
violence explosion hostage terror clashes tragedy tragic victims casualties evacuated emergency warning alert
दुर्घटना हादसा भूस्खलन बाढ़ ध्वस्त बंद किल्लत कमी देरी क्षतिग्रस्त मौत मृत घायल विरोध भ्रष्टाचार घोटाला खराब संकट
खतरा प्रदूषित लापता शिकायत गड्ढे आग बर्बाद परेशान जाम बदहाल नाराज
""")
POSITIVE = _nfc("""
restored inaugurated inauguration relief improved improvement completed success successful launched approved
sanctioned benefit benefits welcome praised praise good great best safe rescued rescue reopened resumed celebrated
award awarded achievement progress subsidy boost clean cleaned opened support supported helped happy grateful thanks
बहाल उद्घाटन राहत सुधार पूर्ण सफल शुरू मंजूर स्वीकृत लाभ स्वागत सराहना अच्छा बेहतर सुरक्षित बचाव पुरस्कार उपलब्धि
प्रगति खुश धन्यवाद मदद
""")
NEGATIONS = _nfc("not no never without cannot cant नहीं बिना न")


def score_text(text: str) -> tuple[str, float]:
    """Returns (label, score in (-1, 1)). A negation within the 2 preceding tokens flips a sentiment word."""
    toks = [unicodedata.normalize("NFC", t) for t in _SPLIT.split(text.lower()) if t]
    raw = 0.0
    for i, t in enumerate(toks):
        w = 1.0 if t in POSITIVE else -1.0 if t in NEGATIVE else 0.0
        if w and any(p in NEGATIONS for p in toks[max(0, i - 2):i]):
            w = -w
        raw += w
    score = raw / (abs(raw) + 2.0)  # saturating squash into (-1, 1)
    label = "negative" if score <= -0.2 else "positive" if score >= 0.2 else "neutral"
    return label, round(score, 4)
