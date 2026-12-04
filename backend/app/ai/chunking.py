import re

_SENT = re.compile(r"(?<=[.!?।॥])\s+")
_PARA = re.compile(r"\n\s*\n")


def chunk_text(text: str, max_chars: int = 800) -> list[str]:
    """Paragraph/sentence-aware chunking (handles Devanagari danda). Carries one short sentence of overlap."""
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0

    def flush() -> None:
        nonlocal cur, cur_len
        if cur:
            chunks.append(" ".join(cur).strip())
            tail = cur[-1] if len(cur[-1]) <= 200 else None
            cur, cur_len = ([tail] if tail else []), (len(tail) if tail else 0)

    for para in _PARA.split(text):
        for sent in _SENT.split(" ".join(para.split())):
            if not sent:
                continue
            while len(sent) > max_chars:  # pathological long sentence: hard split
                if cur_len:
                    flush()
                chunks.append(sent[:max_chars])
                sent = sent[max_chars:]
                cur, cur_len = [], 0
            if cur_len + len(sent) + 1 > max_chars and cur_len:
                flush()
            cur.append(sent)
            cur_len += len(sent) + 1
    if cur and (len(cur) > 1 or not chunks or cur[0] != chunks[-1].split(" ")[-1]):
        chunks.append(" ".join(cur).strip())
    # drop a trailing chunk that is only the carried-over overlap
    out: list[str] = []
    for c in chunks:
        if c and (not out or c != out[-1]) and not (out and out[-1].endswith(c)):
            out.append(c)
    return out
