"""Yellow Book USA (Hibu/Yellow Pages) ad check on Google Ads Transparency Center.

Loads the public domain search page in a real browser, waits for the page's own
results to load and reads them. Paced 5-10 s apart. On a CAPTCHA or block the
checker stops for the rest of the run and logs it; it does not try to get around it.
"""
import json
import random
import time
from datetime import datetime, timezone

from . import config, log

LOG = log.get("ads")
YB_ID = "AR15334013461336162305"
YB_NAME = "Yellow Book USA"
URL = "https://adstransparency.google.com/?region=US&domain={domain}"
BLOCK_HINTS = ("unusual traffic", "recaptcha", "/sorry/", "captcha", "are you a robot")


class Blocked(Exception):
    pass


class AdChecker:
    def __init__(self):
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

    def check(self, domain):
        """Returns dict: status (ok|blocked|error|skipped), yb_present, yb_ad_count, last_shown, ..."""
        empty = {"yb_present": "", "yb_ad_count": "", "last_shown": "", "first_shown": "",
                 "total_ads": "", "other_advertisers": ""}
        if self.blocked_reason:
            return {**empty, "status": "skipped", "note": f"skipped: ad checks stopped ({self.blocked_reason})"}
        self._pace()
        ctx = self._browser.new_context(user_agent=config.USER_AGENT, locale="en-US")
        page = ctx.new_page()
        payloads = []

        def on_response(resp):
            if "SearchService/SearchCreatives" in resp.url:
                try:
                    payloads.append(json.loads(resp.text()))
                except Exception:  # noqa: BLE001
                    pass

        page.on("response", on_response)
        try:
            resp = page.goto(URL.format(domain=domain), wait_until="networkidle", timeout=60000)
            try:
                page.wait_for_selector("text=/\\d[\\d,]* ads?|No ads found/", timeout=20000)
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(1500)
            body = page.inner_text("body").lower()
            if (resp and resp.status in (403, 429)) or any(h in body or h in page.url.lower() for h in BLOCK_HINTS):
                self.blocked_reason = f"Google showed a CAPTCHA/block on {domain} at {datetime.now():%Y-%m-%d %H:%M}"
                LOG.error("ADS CHECK STOPPED: %s", self.blocked_reason)
                return {**empty, "status": "blocked", "note": self.blocked_reason}
            if not payloads and "no ads found" not in body:
                return {**empty, "status": "error", "note": "results did not load"}
            return {**self._parse(payloads), "status": "ok", "note": ""}
        except Exception as e:  # noqa: BLE001
            LOG.warning("ads check failed %s: %s", domain, e)
            return {**empty, "status": "error", "note": f"ads check error: {e.__class__.__name__}"}
        finally:
            ctx.close()

    @staticmethod
    def _parse(payloads):
        creatives, total = {}, 0
        for p in payloads:
            for c in p.get("1", []) or []:
                creatives[c.get("2")] = c
            try:
                total = max(total, int(p.get("4") or p.get("5") or 0))
            except ValueError:
                pass
        yb = [c for c in creatives.values() if c.get("1") == YB_ID or YB_NAME.lower() in (c.get("12") or "").lower()]
        others = sorted({c.get("12") for c in creatives.values() if c not in yb and c.get("12")})

        def ts(c, key):
            try:
                return int((c.get(key) or {}).get("1"))
            except (TypeError, ValueError):
                return None

        last = max((t for c in yb if (t := ts(c, "7"))), default=None)
        first = min((t for c in yb if (t := ts(c, "6"))), default=None)
        fmt = lambda t: datetime.fromtimestamp(t, tz=timezone.utc).date().isoformat() if t else ""
        count = len(yb)
        if yb and total > len(creatives):  # only the first page of results was loaded
            count = f"{count}+ (domain total {total})"
        return {
            "yb_present": "yes" if yb else "no",
            "yb_ad_count": count,
            "last_shown": fmt(last),
            "first_shown": fmt(first),
            "total_ads": total or len(creatives),
            "other_advertisers": ", ".join(others),
        }
