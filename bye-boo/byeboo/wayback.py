"""When did the site first show Hibu markers? Uses the Internet Archive (public).

Gives a bracket: the last archived snapshot WITHOUT Hibu markers and the first WITH them.
The Hibu start date falls between the two. Assumes a site stays on Hibu once it moves there.
"""
from datetime import datetime

import requests

from . import config, log

LOG = log.get("wayback")
MARKERS = ("hibuwebsites.com", "websites.hibu.com", "US_HIBU_PRODUCTION", "budurl.com/hibu")
_s = requests.Session()
_s.headers["User-Agent"] = config.USER_AGENT


def _snapshots(domain):
    r = _s.get(
        "https://web.archive.org/cdx/search/cdx",
        params={"url": domain, "output": "json", "fl": "timestamp", "filter": "statuscode:200",
                "collapse": "timestamp:6", "from": "2012"},
        timeout=40,
    )
    r.raise_for_status()
    rows = r.json()
    return [row[0] for row in rows[1:]]


def _has_hibu(domain, ts):
    try:
        r = _s.get(f"https://web.archive.org/web/{ts}id_/http://{domain}/", timeout=40)
        return any(m in r.text for m in MARKERS)
    except requests.RequestException:
        return None


def _d(ts):
    return datetime.strptime(ts[:8], "%Y%m%d").date()


def hibu_since(domain):
    """Returns dict: first_hibu, last_pre_hibu (dates or None), note."""
    try:
        snaps = _snapshots(domain)
    except Exception as e:  # noqa: BLE001
        return {"first_hibu": None, "last_pre_hibu": None, "note": f"Wayback lookup failed: {e}"}
    if not snaps:
        return {"first_hibu": None, "last_pre_hibu": None, "note": "no Wayback snapshots"}
    # the newest snapshot must show Hibu, else we can't date it
    hi = len(snaps) - 1
    newest = _has_hibu(domain, snaps[hi])
    if not newest:
        return {"first_hibu": None, "last_pre_hibu": None,
                "note": f"newest Wayback snapshot ({_d(snaps[hi])}) shows no Hibu markers"}
    if _has_hibu(domain, snaps[0]):
        return {"first_hibu": _d(snaps[0]), "last_pre_hibu": None,
                "note": f"Hibu markers already in the oldest snapshot ({_d(snaps[0])}); on Hibu at least since then"}
    lo = 0  # lo: known non-Hibu, hi: known Hibu
    while hi - lo > 1:
        mid = (lo + hi) // 2
        res = _has_hibu(domain, snaps[mid])
        if res is None:  # fetch failed; narrow conservatively
            snaps.pop(mid)
            hi -= 1
            continue
        if res:
            hi = mid
        else:
            lo = mid
    return {"first_hibu": _d(snaps[hi]), "last_pre_hibu": _d(snaps[lo]),
            "note": f"Hibu start between {_d(snaps[lo])} and {_d(snaps[hi])} (Wayback)"}
