"""Hibu fingerprint rules.

Strong signals (need 2+ for a match), each counted once no matter how often it appears:
  image_host     le-cdn.hibuwebsites.com or cdn.hibuwebsites.com (Hibu's image servers)
  static_host    static-res-cdn.websites.hibu.com
  budurl_footer  budurl.com/hibuprivacy | hibucookie | hibuconditionsofuse | hibunotice
  hibu_paths     /hibu-video-splash | /hibu-eng-menu
  call_tracking  reports.hibu.com phone-tracking script (ybDynamicPhoneInsertion); on 8 of 10 known
                 Hibu sites, and also on sites Hibu markets but did not build
  byline         visible text "By Hibu Websites"
  search_phrase  visible text "Here's what our satisfied customers are saying" (the Hibu search
                 phrase; the user reports every site carrying it is Hibu, and it was on 10 of 10
                 known Hibu test sites). It counts once toward the 2+, so the phrase plus any one
                 Hibu server or footer link is a match; the phrase alone is listed as 1 signal.
Weak signals: the other review-page phrases below (homepage and review page).

Confidence:
  high    3+ strong, or 2 strong plus a review phrase
  medium  exactly 2 strong
  low     1 strong (recorded, NOT a match)
  none    no strong signals
"""
import re

STRONG = {
    "image_host": re.compile(r"(?:le-)?cdn\.hibuwebsites\.com", re.I),
    "static_host": re.compile(r"static-res-cdn\.websites\.hibu\.com", re.I),
    "budurl_footer": re.compile(r"budurl\.com/hibu(?:privacy|cookie|conditionsofuse|notice)", re.I),
    "hibu_paths": re.compile(r"/hibu-(?:video-splash|eng-menu)", re.I),
    "call_tracking": re.compile(r"reports\.hibu\.com|ybDynamicPhoneInsertion", re.I),
}
BYLINE = re.compile(r"\bBy\s+Hibu\s+Websites\b", re.I)
SEARCH_PHRASE = re.compile(r"Here[’']?s\s+what\s+our\s+satisfied\s+customers\s+are\s+saying", re.I)

WEAK = {
    "phrase_what_our": re.compile(r"(?<!s )What our satisfied customers are saying", re.I),
    "phrase_faqs": re.compile(r"Check out these FAQs and give us a call today for more information", re.I),
}

# Recorded for reference only; not part of the user's rule set and never counted.
INFO = {"systemid_us_hibu": re.compile(r"US_HIBU_PRODUCTION")}


def detect(pages):
    """pages: list of (label, html, visible_text). Returns a dict of results."""
    strong, weak, info = {}, {}, {}
    for label, html, text in pages:
        for name, rx in STRONG.items():
            if name not in strong and rx.search(html or ""):
                strong[name] = label
        if "byline" not in strong and BYLINE.search(text or ""):
            strong["byline"] = label
        if "search_phrase" not in strong and (SEARCH_PHRASE.search(text or "") or SEARCH_PHRASE.search(html or "")):
            strong["search_phrase"] = label
        for name, rx in WEAK.items():
            if name not in weak and rx.search(text or ""):
                weak[name] = label
        for name, rx in INFO.items():
            if name not in info and rx.search(html or ""):
                info[name] = label

    n = len(strong)
    if n >= 3 or (n == 2 and weak):
        conf = "high"
    elif n == 2:
        conf = "medium"
    elif n == 1:
        conf = "low"
    else:
        conf = "none"
    return {
        "is_match": n >= 2,
        "confidence": conf,
        "strong": strong,
        "weak": weak,
        "info": info,
        "strong_count": n,
        "has_phrase": "search_phrase" in strong,
        "summary": ", ".join(
            [f"{k}({v})" for k, v in strong.items()] + [f"{k}({v}, weak)" for k, v in weak.items()]
        ),
    }
