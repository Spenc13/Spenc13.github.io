"""Fetch site pages. Plain HTTP first; Playwright only if the server refuses it."""
import re
from urllib.parse import urljoin, urlparse

import requests

from . import config, log

LOG = log.get("fetch")
_session = requests.Session()
_session.headers.update({"User-Agent": config.USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})


def normalize_domain(value):
    value = value.strip().lower()
    if "://" not in value:
        value = "http://" + value
    host = urlparse(value).netloc.split(":")[0]
    return host[4:] if host.startswith("www.") else host


class Page:
    def __init__(self, url, final_url, status, html, headers=None):
        self.url, self.final_url, self.status, self.html = url, final_url, status, html
        self.headers = headers or {}


def get(url, timeout=25):
    try:
        r = _session.get(url, timeout=timeout, allow_redirects=True)
        if r.status_code in (403, 429, 503) or (r.ok and len(r.text) < 500):
            pw = _get_playwright(url)
            if pw:
                return pw
        return Page(url, r.url, r.status_code, r.text if r.ok else "", dict(r.headers))
    except requests.RequestException as e:
        LOG.warning("fetch failed %s: %s", url, e)
        return Page(url, url, 0, "")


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
            pg = b.new_page(user_agent=config.USER_AGENT)
            resp = pg.goto(url, wait_until="domcontentloaded", timeout=45000)
            pg.wait_for_timeout(2500)
            html = pg.content()
            final = pg.url
            b.close()
            return Page(url, final, resp.status if resp else 0, html)
    except Exception as e:  # noqa: BLE001
        LOG.warning("playwright fetch failed %s: %s", url, e)
        return None


def fetch_home(domain):
    for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        page = get(url)
        if page.html:
            return page
    return Page(f"https://{domain}/", f"https://{domain}/", 0, "")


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
