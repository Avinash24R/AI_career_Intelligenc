"""SSRF-safe page fetching.

Every hop (including redirects) must be http/https on port 80/443, resolve only
to public addresses, and the TCP connection is pinned to the address that was
checked, so DNS rebinding cannot swap it afterwards."""
import contextlib
import ipaddress
import json
import re
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import urllib3
from urllib3.util import Timeout

from app.security import clean

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 3
# Sites whose terms forbid automated collection: search results only, never fetched.
NO_FETCH_HOSTS = ("linkedin.com",)


class UnsafeURL(ValueError):
    pass


class FetchError(RuntimeError):
    pass


@dataclass
class Page:
    url: str
    status: int
    text: str = ""
    job_posting: dict = field(default_factory=dict)


def resolve_public(url: str) -> tuple[str, str, int]:
    """Returns (ip, hostname, port) or raises UnsafeURL."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL("only http and https are allowed")
    if parts.username or parts.password:
        raise UnsafeURL("credentials in URL")
    host = parts.hostname
    if not host:
        raise UnsafeURL("no host")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeURL("bad port") from exc
    if port not in (80, 443):
        raise UnsafeURL("port not allowed")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeURL("host does not resolve") from exc
    addresses = []
    for info in infos:
        raw_address = info[4][0]
        if isinstance(raw_address, str):
            addresses.append(ipaddress.ip_address(raw_address.split("%")[0]))
    for address in addresses:
        mapped = getattr(address, "ipv4_mapped", None)
        if not (mapped or address).is_global or address.is_multicast:
            raise UnsafeURL("address is not public")
    if not addresses:
        raise UnsafeURL("host does not resolve")
    return str(addresses[0]), host, port


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer", "iframe"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ld_json: list[str] = []
        self._skip = 0
        self._ld = False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._ld = True
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self._ld = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._ld:
            self.ld_json.append(data)
        elif not self._skip and data.strip():
            self.parts.append(data.strip())


def _find_job_posting(node) -> dict:
    if isinstance(node, list):
        for item in node:
            if found := _find_job_posting(item):
                return found
    if isinstance(node, dict):
        if node.get("@type") == "JobPosting":
            return node
        return _find_job_posting(node.get("@graph", []))
    return {}


def parse_html(html: str) -> tuple[str, dict]:
    parser = _TextExtractor()
    with contextlib.suppress(AssertionError, ValueError):  # malformed markup: keep what was parsed
        parser.feed(html)
    posting = {}
    for block in parser.ld_json:
        try:
            posting = _find_job_posting(json.loads(block))
        except (ValueError, RecursionError):
            continue
        if posting:
            break
    text = clean(" ".join(parser.parts), 40_000)
    if posting.get("description"):
        body = re.sub(r"<[^>]+>", " ", str(posting["description"]))
        text = clean(f"{body} {text}", 40_000)
    return text, posting


def _request(url: str, ip: str, host: str, port: int):
    parts = urlsplit(url)
    timeout = Timeout(connect=5, read=10)
    if parts.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(ip, port, timeout=timeout, server_hostname=host, assert_hostname=host)
    else:
        pool = urllib3.HTTPConnectionPool(ip, port, timeout=timeout)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return pool.urlopen("GET", path, redirect=False, retries=False, preload_content=False, decode_content=True,
                        headers={"Host": parts.netloc, "User-Agent": "career-research/1.0",
                                 "Accept": "text/html,text/plain"})


def fetch(url: str) -> Page:
    for _ in range(MAX_REDIRECTS + 1):
        host_name = (urlsplit(url).hostname or "").lower()
        if any(host_name == h or host_name.endswith("." + h) for h in NO_FETCH_HOSTS):
            raise FetchError("site is not fetched by policy")
        ip, host, port = resolve_public(url)
        try:
            response = _request(url, ip, host, port)
        except urllib3.exceptions.HTTPError as exc:
            raise FetchError(type(exc).__name__) from exc
        try:
            if response.status in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise FetchError("redirect without location")
                url = urljoin(url, location)
                continue
            if response.status != 200:
                return Page(url, response.status)
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in ("text/html", "text/plain", "application/xhtml+xml"):
                raise FetchError("unsupported content type")
            body = b""
            try:
                # decode_content counts decompressed bytes, so a gzip bomb stops here too.
                for chunk in response.stream(65536, decode_content=True):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
            except urllib3.exceptions.HTTPError as exc:
                raise FetchError(type(exc).__name__) from exc
            html = body[:MAX_BYTES].decode("utf-8", "replace")
            text, posting = parse_html(html)
            return Page(url, 200, text, posting)
        finally:
            response.release_conn()
            response.close()
    raise FetchError("too many redirects")
