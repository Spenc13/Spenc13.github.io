"""Fetch site pages. Plain HTTP first; Playwright only if the server refuses it."""
import re
from urllib.parse import urljoin, urlparse

import requests

from . import config, log

LOG = log.get("fetch")
# Two identities. Some hosts (SiteGround and others) drop requests that claim to be Chrome but
# aren't a real browser; others (some Cloudflare setups) refuse non-browser clients. Try both.
_plain_session = requests.Session()
_plain_session.headers.update({"User-Agent": "ByeBoo/1.0 (site check)",
                               "Accept-Language": "en-US,en;q=0.9"})
_session = requests.Session()
_session.headers.update({"User-Agent": config.USER_AGENT, "Accept-Language": "en-US,en;q=0.9",
                         "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})


def normalize_domain(value):
    value = value.strip().lower()
    if "://" not in value:
        value = "http://" + value
    host = urlparse(value).netloc.split(":")[0]
    return host[4:] if host.startswith("www.") else host


class Page:
    def __init__(self, url, final_url, status, html, headers=None, error="", via="http"):
        self.url, self.final_url, self.status, self.html = url, final_url, status, html
        self.headers = headers or {}
        self.error, self.via = error, via


def _one(session, url, timeout):
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        err = "" if r.ok else f"HTTP {r.status_code}"
        return Page(url, r.url, r.status_code, r.text if r.ok else "", dict(r.headers), err)
    except requests.RequestException as e:
        return Page(url, url, 0, "", error=f"{e.__class__.__name__}")


def _plain(url, timeout):
    """Fast fetch without a browser, as a plain client and then as Chrome. Never raises."""
    first = _one(_plain_session, url, timeout)
    if _usable(first):
        return first
    second = _one(_session, url, timeout)
    if _usable(second):
        return second
    second.error = " / ".join(dict.fromkeys(x for x in (first.error, second.error) if x)) or "empty page"
    return second


def _usable(page):
    return bool(page and page.html and len(page.html) >= 500)


def get(url, timeout=25, browser_fallback=True):
    """Plain HTTP first; if the site refuses it (blocked, error page, connection reset,
    bot check), load it in a real browser instead."""
    page = _plain(url, timeout)
    if _usable(page) or not browser_fallback:
        return page
    pw = _get_playwright(url)
    if _usable(pw):
        return pw
    if pw and pw.error and not page.error:
        page.error = pw.error
    page.error = (page.error or "empty page") + (f"; browser: {pw.error}" if pw and pw.error else "")
    return page


def head_ok(url, timeout=15):
    try:
        r = _session.get(url, timeout=timeout, allow_redirects=True, stream=True)
        r.close()
        return r.status_code == 200
    except requests.RequestException:
        return False


def get_text(url, timeout=20):
    try:
        r = _session.get(url, timeout=timeout)
        return r.text if r.ok else ""
    except requests.RequestException:
        return ""


def _get_playwright(url):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(**config.launch_kwargs())
            try:
                pg = b.new_page(user_agent=config.USER_AGENT, locale="en-US")
                resp = pg.goto(url, wait_until="domcontentloaded", timeout=30000)
                try:  # let bot checks / redirects finish
                    pg.wait_for_load_state("networkidle", timeout=10000)
                except Exception:  # noqa: BLE001
                    pass
                pg.wait_for_timeout(1500)
                html, final = pg.content(), pg.url
                status = resp.status if resp else 0
                return Page(url, final, status, html, via="browser",
                            error="" if len(html) >= 500 else f"browser got HTTP {status}")
            finally:
                b.close()
    except Exception as e:  # noqa: BLE001
        LOG.warning("browser fetch failed %s: %s", url, e)
        return Page(url, url, 0, "", error=f"browser {e.__class__.__name__}", via="browser")


def fetch_home(domain):
    """Homepage: fast tries first, then a real browser if the site refused all of them."""
    tried = []
    for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        page = _plain(url, 15)
        if _usable(page):
            return page
        tried.append(page.error or "empty page")
    for url in (f"https://{domain}/", f"https://www.{domain}/"):
        pw = _get_playwright(url)
        if _usable(pw):
            return pw
        tried.append(pw.error if pw else "browser unavailable")
    return Page(f"https://{domain}/", f"https://{domain}/", 0, "",
                error="; ".join(dict.fromkeys(tried)))


SUBPAGE_KEYS = {
    "reviews": re.compile(r"review|testimonial", re.I),
    "about": re.compile(r"about|our-team|our-story|who-we-are|meet", re.I),
    "contact": re.compile(r"contact", re.I),
    "faq": re.compile(r"faq", re.I),
}


def find_subpages(base_url, links):
    """links: list of (href, text). Returns {kind: absolute_url} on the same site."""
    host = normalize_domain(base_url)
    found = {}
    for href, text in links:
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absu = urljoin(base_url, href)
        if normalize_domain(absu) != host:
            continue
        path = urlparse(absu).path
        for kind, rx in SUBPAGE_KEYS.items():
            if kind not in found and (rx.search(path) or rx.search(text or "")):
                found[kind] = absu.split("#")[0]
    return found
