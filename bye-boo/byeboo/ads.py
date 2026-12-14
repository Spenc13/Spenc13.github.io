"""Ad checks on Google's Ads Transparency Center.

Two things, each switchable:
- Yellow Book USA (Hibu/Yellow Pages) ads pointing at the business's website.
- The business's own ads (any other advertiser): ads pointing at its website, plus an
  advertiser-name lookup that finds ads pointing somewhere else (call-only ads, other sites).

Loads the public pages in a real browser and reads the page's own results. Paced 5-10 s
apart. On a CAPTCHA or block the checker stops for the rest of the run and logs it; it does
not try to get around it.
"""
import json
import random
import re
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher

from . import config, log

LOG = log.get("ads")
YB_ID = "AR15334013461336162305"
YB_NAME = "Yellow Book USA"
HOME = "https://adstransparency.google.com/?region=US"
URL = "https://adstransparency.google.com/?region=US&domain={domain}"
ADV_URL = "https://adstransparency.google.com/advertiser/{id}?region=US"
BLOCK_HINTS = ("unusual traffic", "recaptcha", "/sorry/", "captcha", "are you a robot")
NAME_MATCH_MIN = 0.9
SUFFIXES = r"\b(inc|incorporated|llc|l l c|corp|corporation|co|company|ltd|limited|pllc|pc|lp|llp|the|of)\b"
GENERIC = re.compile(r"^(roofing|roofers?|plumbing|plumbers?|hvac|heating|cooling|air|conditioning|electric|"
                     r"electrical|electricians?|tree|trees|service|services|contractors?|construction|home|"
                     r"solutions|pros?|and|&|\s)+$", re.I)


class Blocked(Exception):
    pass


def norm_name(name):
    n = (name or "").lower().replace("&", " and ")
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    n = re.sub(SUFFIXES, " ", n)
    return " ".join(n.split())


def names_match(a, b):
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return False
    return a == b or SequenceMatcher(None, a, b).ratio() >= NAME_MATCH_MIN


def _ts(c, key):
    try:
        return int((c.get(key) or {}).get("1"))
    except (TypeError, ValueError, AttributeError):
        return None


def _day(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).date().isoformat() if t else ""


def _summ(creatives):
    """count, first shown, last shown for a list of creatives."""
    last = max((t for c in creatives if (t := _ts(c, "7"))), default=None)
    first = min((t for c in creatives if (t := _ts(c, "6"))), default=None)
    return len(creatives), _day(first), _day(last)


class AdChecker:
    def __init__(self, yb=True, own=True, by_name=True):
        self.yb, self.own, self.by_name = yb, own, by_name
        self._pw = self._browser = None
        self._last = 0.0
        self.blocked_reason = ""

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(**config.launch_kwargs())
        return self

    def __exit__(self, *a):
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def _pace(self):
        wait = random.uniform(config.ADS_DELAY_MIN, config.ADS_DELAY_MAX) - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def _blocked(self, page, resp, what):
        body = page.inner_text("body").lower()
        if (resp and resp.status in (403, 429)) or any(h in body or h in page.url.lower() for h in BLOCK_HINTS):
            self.blocked_reason = f"Google showed a CAPTCHA/block on {what} at {datetime.now():%Y-%m-%d %H:%M}"
            LOG.error("ADS CHECK STOPPED: %s", self.blocked_reason)
            raise Blocked(self.blocked_reason)
        return body

    def _load(self, url, what, rpc="SearchService/SearchCreatives", action=None):
        """Opens url (or runs action on the home page) and returns (captured rpc payloads, page text)."""
        self._pace()
        ctx = self._browser.new_context(user_agent=config.USER_AGENT, locale="en-US")
        page = ctx.new_page()
        payloads = []

        def on_response(resp):
            if rpc in resp.url:
                try:
                    payloads.append(json.loads(resp.text()))
                except Exception:  # noqa: BLE001
                    pass

        page.on("response", on_response)
        try:
            resp = page.goto(url, wait_until="networkidle", timeout=60000)
            if action:
                action(page)
            else:
                try:
                    page.wait_for_selector("text=/\\d[\\d,]* ads?|No ads found/", timeout=20000)
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(1500)
            body = self._blocked(page, resp, what)
            return payloads, body
        finally:
            ctx.close()

    @staticmethod
    def _creatives(payloads):
        creatives, total = {}, 0
        for p in payloads:
            for c in p.get("1", []) or []:
                creatives[c.get("2")] = c
            try:
                total = max(total, int(p.get("4") or p.get("5") or 0))
            except (TypeError, ValueError):
                pass
        return list(creatives.values()), total

    def check(self, domain, name=""):
        """Returns a dict: status (ok|blocked|error|skipped), note, Yellow Book fields
        (yb_present, yb_ad_count, first_shown, last_shown) and own-ad fields (own_present,
        own_ad_count, own_first_shown, own_last_shown, own_advertisers)."""
        out = {"yb_present": "", "yb_ad_count": "", "last_shown": "", "first_shown": "", "total_ads": "",
               "own_present": "", "own_ad_count": "", "own_first_shown": "", "own_last_shown": "",
               "own_advertisers": "", "status": "ok", "note": ""}
        if not (self.yb or self.own):
            return {**out, "status": "skipped", "note": "ad checks turned off"}
        if self.blocked_reason:
            return {**out, "status": "skipped", "note": f"skipped: ad checks stopped ({self.blocked_reason})"}
        try:
            payloads, body = self._load(URL.format(domain=domain), domain)
            if not payloads and "no ads found" not in body:
                return {**out, "status": "error", "note": "results did not load"}
            creatives, total = self._creatives(payloads)
            yb = [c for c in creatives if c.get("1") == YB_ID or YB_NAME.lower() in (c.get("12") or "").lower()]
            own = [c for c in creatives if c not in yb]
            if self.yb:
                n, first, last = _summ(yb)
                if yb and total > len(creatives):  # only the first page of results was loaded
                    n = f"{n}+ (domain total {total})"
                out.update(yb_present="yes" if yb else "no", yb_ad_count=n, first_shown=first, last_shown=last,
                           total_ads=total or len(creatives))
            if self.own:
                advertisers = {}
                for c in own:
                    advertisers.setdefault(c.get("1"), {"name": c.get("12") or "unknown advertiser", "how": "website",
                                                        "creatives": []})["creatives"].append(c)
                if self.by_name:
                    for adv in self._by_name(name, set(advertisers) | {YB_ID}):
                        advertisers[adv["id"]] = adv
                self._own_fields(out, advertisers, own_partial=bool(own) and total > len(creatives))
            return out
        except Blocked as e:
            return {**out, "status": "blocked", "note": str(e)}
        except Exception as e:  # noqa: BLE001
            LOG.warning("ads check failed %s: %s", domain, e)
            return {**out, "status": "error", "note": f"ads check error: {e.__class__.__name__}"}

    def _by_name(self, name, known_ids):
        """Advertiser accounts whose name matches the business name. Blocked propagates."""
        if not name or len(norm_name(name)) < 4 or GENERIC.match(norm_name(name)):
            return []

        def type_name(page):
            box = page.locator("input").first
            box.click()
            box.type(name[:60], delay=40)
            page.wait_for_timeout(3500)

        payloads, _ = self._load(HOME, f"name search '{name}'", rpc="SearchService/SearchSuggestions",
                                 action=type_name)
        found = []
        for p in payloads:
            for s in p.get("1", []) or []:
                adv = s.get("1") or {}
                adv_id, adv_name, country = adv.get("2"), adv.get("1"), adv.get("3")
                if (not adv_id or adv_id in known_ids or country not in ("US", None)
                        or not names_match(name, adv_name) or any(f["id"] == adv_id for f in found)):
                    continue
                found.append({"id": adv_id, "name": adv_name, "how": "business name", "creatives": []})
        for adv in found[:2]:
            payloads, _ = self._load(ADV_URL.format(id=adv["id"]), f"advertiser '{adv['name']}'")
            adv["creatives"], adv["total"] = self._creatives(payloads)
        return found[:2]

    @staticmethod
    def _own_fields(out, advertisers, own_partial):
        allc = [c for a in advertisers.values() for c in a["creatives"]]
        n, first, last = _summ(allc)
        partial = own_partial or any(a.get("total", 0) > len(a["creatives"]) for a in advertisers.values())
        names = []
        for a in advertisers.values():
            k = len(a["creatives"])
            tot = a.get("total") or k
            label = f"{a['name']} ({tot if tot >= k else k} ads, found by {a['how']}"
            label += ", check it is the same business)" if a["how"] == "business name" else ")"
            names.append(label)
        out.update(own_present="yes" if advertisers else "no",
                   own_ad_count=(f"{n}+" if partial else n) if advertisers else 0,
                   own_first_shown=first, own_last_shown=last, own_advertisers="; ".join(names))
