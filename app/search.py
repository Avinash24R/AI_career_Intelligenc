"""SearchAPI.io Google search: cached, budgeted, retried and de-duplicated."""
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from app.config import Settings
from app.obs import event
from app.security import clean
from app.store import Store

_TRACKING = ("utm_", "gclid", "fbclid", "trk", "ref", "src")


class SearchError(RuntimeError):
    pass


def canonical_url(url: str) -> str:
    """Drops tracking parameters and fragments. Keeps the rest: many career
    sites identify the vacancy in the query string (?gh_jid=123)."""
    parts = urlsplit(url.strip())
    query = sorted((k, v) for k, v in parse_qsl(parts.query)
                   if not any(k.lower() == t or (t.endswith("_") and k.lower().startswith(t)) for t in _TRACKING))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/",
                       urlencode(query), ""))


class Searcher:
    def __init__(self, settings: Settings, store: Store, session=None, sleep=time.sleep):
        self.settings, self.store, self.sleep = settings, store, sleep
        self.session = session or requests.Session()
        self.used = 0
        self._lock = threading.Lock()

    def search(self, query: str, num: int = 8) -> list[dict]:
        key = self.store.key("search", query, str(num), self.settings.search_country)
        if (hit := self.store.get(key)) is not None:
            return hit
        with self._lock:
            if self.used >= self.settings.max_searches:
                raise SearchError("search budget for this run is used up (MAX_SEARCHES_PER_RUN)")
            self.used += 1
        data = self._call(query, num)
        rows, seen = [], set()
        for row in data.get("organic_results", []):
            link = str(row.get("link", ""))
            if not link.startswith(("http://", "https://")):
                continue
            link = canonical_url(link)
            if link not in seen:
                seen.add(link)
                rows.append({"title": clean(row.get("title", ""), 200), "url": link,
                             "snippet": clean(row.get("snippet", ""), 500)})
        self.store.put(key, rows, ttl=24 * 3600)
        return rows

    def _call(self, query: str, num: int) -> dict:
        params = {"engine": "google", "q": query, "num": min(num, 20), "hl": "en",
                  "gl": self.settings.search_country, "api_key": self.settings.serpapi_key}
        reason = "unknown"
        for attempt in range(3):
            try:
                response = self.session.get("https://www.searchapi.io/api/v1/search", params=params,
                                            timeout=25, allow_redirects=False)
            except requests.RequestException as exc:
                # The exception text contains the URL with api_key: keep the type only.
                reason = type(exc).__name__
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise SearchError("search returned invalid JSON") from exc
                reason = f"HTTP {response.status_code}"
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
            if attempt < 2:
                self.sleep(2 ** attempt)
        event("search_failed", reason=reason)
        raise SearchError(f"search failed: {reason}")
