"""SearchAPI.io Google Search and Google Jobs: cached, budgeted, retried and de-duplicated."""
import re
import threading
import time
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from app.config import Settings
from app.obs import event
from app.security import clean
from app.store import Store

_TRACKING = ("utm_", "gclid", "fbclid", "trk", "ref", "src")


class SearchError(RuntimeError):
    pass


def _usable(link: str) -> bool:
    """Search results sometimes carry Google redirect links whose target is hidden."""
    if not link.startswith(("http://", "https://")):
        return False
    parts = urlsplit(link)
    host = parts.hostname or ""
    return not (re.match(r"(www\.)?google\.[a-z.]+$", host) and parts.path in ("/goto", "/url", "/search"))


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

    def _spend(self) -> None:
        with self._lock:
            if self.used >= self.settings.max_searches:
                raise SearchError("search budget for this run is used up (MAX_SEARCHES_PER_RUN)")
            self.used += 1

    def search(self, query: str, num: int = 8, page: int = 1) -> list[dict]:
        key = self.store.key("search", query, str(num), str(page), self.settings.search_country)
        if (hit := self.store.get(key)) is not None:
            return hit
        self._spend()
        params = {"engine": "google", "q": query, "num": min(num, 20), "page": page}
        data = self._call(params)
        rows, seen = [], set()
        for row in data.get("organic_results", []):
            link = str(row.get("link", ""))
            if not _usable(link):
                continue
            link = canonical_url(link)
            if link not in seen:
                seen.add(link)
                rows.append({"title": clean(row.get("title", ""), 200), "url": link,
                             "snippet": clean(row.get("snippet", ""), 500)})
        self.store.put(key, rows, ttl=24 * 3600)
        return rows

    def jobs(self, query: str, location: str = "",
             page_token: str = "") -> tuple[list[dict], str]:  # nosec B107
        """Google Jobs listings (engine=google_jobs). Returns (jobs, next page token).
        The employer, title and apply link come from structured fields, not from a model."""
        key = self.store.key("jobs", query, location, page_token, self.settings.search_country)
        if (hit := self.store.get(key)) is not None:
            return hit["jobs"], hit["next"]
        self._spend()
        params = {"engine": "google_jobs", "q": query}
        if location:
            params["location"] = location
        if page_token:
            params["next_page_token"] = page_token
        try:
            data = self._call(params)
        except SearchError as exc:
            if not location or "HTTP 400" not in str(exc):
                raise
            # The provider did not recognise the location name: put it in the query instead.
            params.pop("location")
            params["q"] = f"{query} {location}"
            self._spend()
            data = self._call(params)
        jobs = []
        for row in data.get("jobs", []):
            links = [(str(o.get("source", "")), str(o.get("link", "")))
                     for o in row.get("apply_links") or [] if isinstance(o, dict)]
            links.append(("", str(row.get("apply_link", ""))))
            links.append(("Google Jobs", str(row.get("sharing_link", ""))))
            url = next((link for _, link in links if _usable(link)), "")
            if not url and str(row.get("sharing_link", "")).startswith("https://"):
                url = str(row["sharing_link"])
            company, title = clean(row.get("company_name", ""), 100), clean(row.get("title", ""), 150)
            if not (url and company and title):
                continue
            detected = row.get("detected_extensions") or {}
            jobs.append({"company": company, "title": title, "location": clean(row.get("location", ""), 100),
                         "url": url, "via": clean(row.get("via", ""), 80),
                         "posted": clean(detected.get("posted_at", ""), 40),
                         "description": clean(row.get("description", ""), 5000),
                         "apply_links": [{"source": clean(s, 60), "url": u} for s, u in links[:-2]
                                         if _usable(u)][:5]})
        token = str((data.get("pagination") or {}).get("next_page_token", ""))
        self.store.put(key, {"jobs": jobs, "next": token}, ttl=12 * 3600)
        return jobs, token

    def _call(self, extra: dict) -> dict:
        params = {**extra, "hl": "en", "gl": self.settings.search_country, "api_key": self.settings.search_key}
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


class SearchProvider(Protocol):
    def search(self, query: str, num: int = 8, page: int = 1) -> list[dict]: ...
