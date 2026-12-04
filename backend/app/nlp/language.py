def _is_devanagari_letter(ch: str) -> bool:
    o = ord(ch)
    # Devanagari block minus danda/double danda (U+0964-0965) and digits (U+0966-096F)
    return 0x0900 <= o <= 0x097F and not (0x0964 <= o <= 0x096F)


def detect_language(text: str) -> str:
    """Script-based detection: 'en' (Latin), 'hi' (Devanagari), 'mixed' (code-mixed), 'und' (no letters).

    Limitations (deliberate, not hidden):
    - 'hi' means *Devanagari script*. Hindi, Garhwali and Kumaoni are all written in Devanagari and cannot be
      told apart without a labelled corpus, which this project does not yet have.
    - Romanised Hindi ("Hinglish" in Latin letters) is reported as 'en'.
    """
    deva = sum(1 for c in text if _is_devanagari_letter(c))
    latin = sum(1 for c in text if ("a" <= c <= "z") or ("A" <= c <= "Z"))
    total = deva + latin
    if total == 0:
        return "und"
    ratio = deva / total
    return "hi" if ratio >= 0.8 else "en" if ratio <= 0.2 else "mixed"
