"""The agent's own browser. It types search words into a search engine, opens results and reads them,
in a window you can watch. It can look, not act:

 * only GET/HEAD requests leave the browser, so it cannot post a form, log in, send or apply;
 * only public addresses are reachable (no localhost, private network or cloud metadata);
 * LinkedIn is never opened, downloads are refused, and a CAPTCHA stops the run (never bypassed);
 * it uses a fresh profile, so none of your cookies or saved passwords are in it.

It does not control the rest of your desktop. Residual risk: Chromium resolves names itself, so a hostile
DNS server could swap addresses between the check and the connection. Run it on a VM without private
services you care about."""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from app.fetch import NO_FETCH_HOSTS, UnsafeURL, resolve_public
from app.obs import event
from app.search import canonical_url
from app.security import clean, looks_injected

DEFAULT_ENGINE = "https://duckduckgo.com/"
CAPTCHA_MARKERS = ("captcha", "are you a robot", "unusual traffic", "verify you are human",
                   "select all squares")


class BrowserError(RuntimeError):
    pass


@lru_cache(maxsize=512)
def _public_host(scheme: str, netloc: str) -> bool:
    try:
        resolve_public(f"{scheme}://{netloc}/")
    except UnsafeURL:
        return False
    return True


def allowed(url: str, method: str = "GET") -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if method not in ("GET", "HEAD") or parts.scheme not in ("http", "https"):
        return False
    if any(host == h or host.endswith("." + h) for h in NO_FETCH_HOSTS):
        return False
    return _public_host(parts.scheme, parts.netloc)


def unwrap(url: str) -> str:
    """DuckDuckGo may wrap a result as /l/?uddg=<real address>."""
    parts = urlsplit(url)
    if (parts.hostname or "").endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        return parse_qs(parts.query).get("uddg", [url])[0]
    return url


class AgentBrowser:
    """All Playwright calls run on one thread, because Playwright is not thread-safe
    and the workflow analyses companies in parallel."""

    def __init__(self, shots: Path, show: bool = False, engine: str = "", allow=allowed, delay: float = 1.0):
        self.shots, self.show, self.allow, self.delay = Path(shots), show, allow, delay
        self.engine = engine or os.getenv("BROWSER_SEARCH_URL", DEFAULT_ENGINE)
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
        self._play = self._browser = self._page = None
        self._count = 0

    def _start(self) -> None:
        if self._page:
            return
        try:
            from playwright.sync_api import sync_playwright  # optional dependency
        except ImportError as exc:
            raise BrowserError("Browser support is not installed: pip install -r requirements-browser.txt && "
                               "python -m playwright install --with-deps chromium") from exc
        if self.show and os.name == "posix" and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
            raise BrowserError("No screen found. On a VM use a desktop session (VNC) or drop --show.")
        self._play = sync_playwright().start()
        options = {"headless": not self.show, "slow_mo": 150 if self.show else 0}
        if path := os.getenv("BROWSER_PATH"):
            options["executable_path"] = path
        self._browser = self._play.chromium.launch(**options)
        context = self._browser.new_context(accept_downloads=False, service_workers="block")
        context.route("**/*", lambda route: route.continue_()
                      if self.allow(route.request.url, route.request.method) else route.abort())
        route_web_socket = getattr(context, "route_web_socket", None)
        if route_web_socket is not None:
            route_web_socket("**/*", lambda ws: ws.close())
        self._page = context.new_page()
        self._page.set_default_timeout(20_000)

    def _run(self, work, *args):
        def job():
            try:
                self._start()
                return work(*args)
            except BrowserError:
                raise
            except Exception as exc:  # Playwright errors: keep the run alive, report the type
                raise BrowserError(f"browser: {type(exc).__name__}: {str(exc).splitlines()[0][:200]}") from exc
        return self._thread.submit(job).result()

    def start(self) -> None:
        """Fail early, with the reason, if the browser cannot open."""
        self._run(lambda: None)

    def _text(self) -> str:
        return self._page_obj().inner_text("body")

    def _screenshot(self, label: str) -> str:
        self.shots.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._count += 1
        target = self.shots / f"{self._count:03d}-{label}.png"
        self._page_obj().screenshot(path=str(target))
        os.chmod(target, 0o600)
        return str(target)

    def _check_captcha(self) -> None:
        text = self._text().lower()
        if len(text) < 3000 and any(marker in text for marker in CAPTCHA_MARKERS):
            self._screenshot("blocked")
            raise BrowserError("the site asked for a human check. Stopped; it is not bypassed.")

    def _search(self, query: str, num: int) -> list[dict]:
        time.sleep(self.delay)
        page = self._page_obj()
        page.goto(self.engine, wait_until="domcontentloaded")
        box = page.locator('input[name="q"], textarea[name="q"]').first
        box.click()
        box.press_sequentially(query, delay=60)
        box.press("Enter")
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(2500)
        self._screenshot("search")
        self._check_captcha()
        found = page.eval_on_selector_all(
            'a[data-testid="result-title-a"], li.b_algo h2 a, a.result__a, h2 a, h3 a',
            "els => els.map(a => ({title: a.innerText, url: a.href, "
            "snippet: (a.closest('article, li') || {}).innerText || ''}))")
        own = (urlsplit(self.engine).hostname or "").removeprefix("www.")
        rows, seen = [], set()
        for row in found:
            url = unwrap(str(row.get("url", "")))
            if not url.startswith(("http://", "https://")) or own in (urlsplit(url).hostname or ""):
                continue
            url = canonical_url(url)
            if url not in seen and clean(row.get("title", ""), 200):
                seen.add(url)
                rows.append({"title": clean(row["title"], 200), "url": url,
                             "snippet": clean(row.get("snippet", ""), 500)})
        return rows[:num]

    def _read(self, url: str) -> dict:
        if not self.allow(url, "GET"):
            raise BrowserError("address blocked by policy")
        time.sleep(self.delay)
        page = self._page_obj()
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        self._check_captcha()
        text = clean(self._text(), 4000)
        return {"url": url, "title": clean(page.title(), 200), "text": text,
                "screenshot": self._screenshot("page"), "suspicious": looks_injected(text)}

    def search(self, query: str, num: int = 8, page: int = 1) -> list[dict]:
        if page > 1:
            return []
        event("browser_search", query=query[:120])
        return self._run(self._search, query[:200], num)

    def read(self, url: str) -> dict:
        return self._run(self._read, url)

    def close(self) -> None:
        def stop():
            if self._browser:
                self._browser.close()
            if self._play:
                self._play.stop()
        self._thread.submit(stop).result()
        self._thread.shutdown()

    def _page_obj(self) -> Any:
        if self._page is None:
            raise BrowserError("browser page is not initialized")
        return cast(Any, self._page)


class BrowserSearcher:
    """Web searches through the visible browser; job listings still come from the Google Jobs API."""

    def __init__(self, browser: AgentBrowser, api):
        self.browser, self.api = browser, api

    def search(self, query: str, num: int = 8, page: int = 1) -> list[dict]:
        try:
            return self.browser.search(query, num, page) or self.api.search(query, num, page)
        except BrowserError as exc:
            event("browser_fallback", reason=str(exc)[:200])
            return self.api.search(query, num, page)

    def jobs(self, query: str, location: str = "", page_token: str = ""):  # nosec B107
        return self.api.jobs(query, location, page_token)
