"""Server-side fetching of user-supplied URLs, hardened against SSRF.

Blocks non-http(s) schemes, credentials in URLs, and any host that resolves to a non-public address
(loopback, private, link-local incl. cloud metadata 169.254.169.254, multicast, reserved). Redirects are
followed manually and every hop is re-validated. Response size and time are capped.

Known limitation: the hostname is resolved here and again by the HTTP client, so a DNS-rebinding attacker with
control of a DNS server could still race the check. Mitigate in production with an egress firewall / allow-list.
"""
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import get_settings

MAX_REDIRECTS = 3


class UnsafeURL(ValueError):
    pass


class FetchError(RuntimeError):
    pass


def check_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURL("Only http(s) URLs are allowed")
    if not p.hostname:
        raise UnsafeURL("URL has no host")
    if p.username or p.password:
        raise UnsafeURL("Credentials in URLs are not allowed")
    if get_settings().allow_private_feed_urls:
        return
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise UnsafeURL("Host could not be resolved")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise UnsafeURL("URL resolves to a non-public address")


def fetch(url: str) -> bytes:
    s = get_settings()
    headers = {"User-Agent": "JanVaaniBot/0.1", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"}
    with httpx.Client(follow_redirects=False, timeout=s.ingest_timeout_seconds, headers=headers) as c:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url)
            try:
                with c.stream("GET", url) as r:
                    if r.is_redirect:
                        loc = r.headers.get("location")
                        if not loc:
                            raise FetchError("Redirect without Location")
                        url = urljoin(url, loc)
                        continue
                    if r.status_code != 200:
                        raise FetchError(f"HTTP {r.status_code}")
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf.extend(chunk)
                        if len(buf) > s.ingest_max_bytes:
                            raise FetchError("Feed exceeds size limit")
                    return bytes(buf)
            except httpx.HTTPError as e:
                raise FetchError(f"Network error: {type(e).__name__}")
    raise FetchError("Too many redirects")
