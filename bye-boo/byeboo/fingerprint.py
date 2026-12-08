"""Hibu fingerprint rules.

Strong signals (need 2+ for a match), each counted once no matter how often it appears:
  image_host     le-cdn.hibuwebsites.com
  static_host    static-res-cdn.websites.hibu.com
  budurl_footer  budurl.com/hibuprivacy | hibucookie | hibuconditionsofuse | hibunotice
  hibu_paths     /hibu-video-splash | /hibu-eng-menu
  byline         visible text "By Hibu Websites"
Weak signals: the review-page phrases below (homepage and review page).

Confidence:
  high    3+ strong, or 2 strong plus a review phrase
  medium  exactly 2 strong
  low     1 strong (recorded, NOT a match)
  none    no strong signals
"""
import re

STRONG = {
    "image_host": re.compile(r"le-cdn\.hibuwebsites\.com", re.I),
    "static_host": re.compile(r"static-res-cdn\.websites\.hibu\.com", re.I),
    "budurl_footer": re.compile(r"budurl\.com/hibu(?:privacy|cookie|conditionsofuse|notice)", re.I),
    "hibu_paths": re.compile(r"/hibu-(?:video-splash|eng-menu)", re.I),
}
BYLINE = re.compile(r"\bBy\s+Hibu\s+Websites\b", re.I)

WEAK = {
    "phrase_heres_what": re.compile(r"Here[’']s what our satisfied customers are saying", re.I),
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
        "summary": ", ".join(
            [f"{k}({v})" for k, v in strong.items()] + [f"{k}({v}, weak)" for k, v in weak.items()]
        ),
    }
