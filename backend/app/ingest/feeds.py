"""RSS 2.0 and Atom 1.0 parsing. XML is parsed with defusedxml (no entity expansion, no DTDs, no XXE)."""
import html
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET
from xml.etree.ElementTree import Element, ParseError  # noqa: S405  (types/exception only; parsing uses defusedxml)

ATOM = "{http://www.w3.org/2005/Atom}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
MAX_ENTRIES = 200


class FeedError(ValueError):
    pass


@dataclass
class Entry:
    guid: str | None
    title: str
    text: str
    url: str | None
    published: datetime | None


class _Strip(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def strip_html(s: str) -> str:
    p = _Strip()
    try:
        p.feed(s)
        p.close()
    except Exception:  # malformed markup: fall back to the raw text
        return " ".join(html.unescape(s).split())
    return " ".join(" ".join(p.parts).split())


def _txt(el: Element | None) -> str:
    # itertext(): some feeds put unescaped markup (<b>, <p>) inside <title>/<description>; keep that text.
    return "".join(el.itertext()).strip() if el is not None else ""


def _date(s: str) -> datetime | None:
    s = s.strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)  # RFC 822 (RSS)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # ISO 8601 (Atom)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_feed(data: bytes) -> list[Entry]:
    try:
        root = SafeET.fromstring(data, forbid_dtd=True)
    except (ParseError, DefusedXmlException) as e:
        raise FeedError(f"Not a valid, safe XML feed ({type(e).__name__})")
    out: list[Entry] = []
    if root.tag == "rss" or root.tag.endswith("}rss"):
        for it in root.iter("item"):
            body = _txt(it.find(CONTENT + "encoded")) or _txt(it.find("description"))
            out.append(Entry(_txt(it.find("guid")) or None, strip_html(_txt(it.find("title"))),
                             strip_html(body), _txt(it.find("link")) or None, _date(_txt(it.find("pubDate")))))
    elif root.tag == ATOM + "feed":
        for en in root.findall(ATOM + "entry"):
            link = None
            for ln in en.findall(ATOM + "link"):
                if ln.get("rel", "alternate") == "alternate" and ln.get("href"):
                    link = ln.get("href")
                    break
            body = _txt(en.find(ATOM + "content")) or _txt(en.find(ATOM + "summary"))
            out.append(Entry(_txt(en.find(ATOM + "id")) or None, strip_html(_txt(en.find(ATOM + "title"))),
                             strip_html(body), link, _date(_txt(en.find(ATOM + "published")) or _txt(en.find(ATOM + "updated")))))
    else:
        raise FeedError("Unsupported feed format (expected RSS 2.0 or Atom)")
    return [e for e in out if e.title or e.text][:MAX_ENTRIES]
