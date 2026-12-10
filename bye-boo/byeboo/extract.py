"""Pull observable facts out of page HTML. Nothing here guesses."""
import json
import re
from datetime import date

from bs4 import BeautifulSoup

PHONE_RX = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?([2-9]\d{2})\)?[\s.\-]?([2-9]\d{2})[\s.\-]?(\d{4})(?!\d)")


def soup(html):
    return BeautifulSoup(html or "", "html.parser")


def visible_text(s):
    s = BeautifulSoup(str(s), "html.parser")
    for t in s(["script", "style", "noscript", "template", "svg"]):
        t.decompose()
    return re.sub(r"[ \t\r\f\v]+", " ", s.get_text("\n")).strip()


def links(s):
    return [(a.get("href", ""), a.get_text(" ", strip=True)) for a in s.find_all("a")]


def fmt_phone(digits):
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def phones_in_order(s):
    """Phone numbers in document order: tel: links and visible text, deduped."""
    s = BeautifulSoup(str(s), "html.parser")
    for t in s(["script", "style", "noscript", "template"]):
        t.decompose()
    out = []
    for el in s.descendants:
        cands = []
        if getattr(el, "name", None) == "a" and (el.get("href") or "").lower().startswith("tel:"):
            cands.append(el["href"][4:])
        elif isinstance(el, str):
            cands.append(el)
        for c in cands:
            for m in PHONE_RX.finditer(c):
                d = "".join(m.groups())
                if d not in out and not d.startswith(("555", "800555")):
                    out.append(d)
    return out


NAME = r"([A-Z][a-z]+(?:\s[A-Z]\.)?(?:\s(?:Mc|Mac|O')?[A-Z][a-z'\-]+){1,2})"
OWNER_PATTERNS = [
    re.compile(r"(?:owned and operated by|founded by|started by|owner[,:]?\s+is)\s+" + NAME),
    re.compile(NAME + r"\s*(?:,|-|–|—|\|)\s*(?:the\s+)?(?:Owner|Co-Owner|Founder|President|Proprietor)\b"),
    re.compile(r"\b(?:Owner|Founder|President)\s*(?:[:\-–—]\s*)" + NAME),
    re.compile(NAME + r"\s+(?:is the|is our)\s+(?:owner|founder|president)"),
]
NOT_A_PERSON = re.compile(
    r"Roof|Plumb|Heat|Air|Electric|Service|Company|LLC|Inc|Tree|Home|Contract|Construction|"
    r"Hibu|Google|Our|The|Call|Contact|Owner|Family|Team|Group|Solutions|Pros?\b|Repair",
)


def owner_name(text_by_page):
    """text_by_page: list of (label, text). Returns (name, page_label) or ('', '')."""
    for label, text in text_by_page:
        flat = re.sub(r"\s+", " ", text or "")
        for rx in OWNER_PATTERNS:
            for m in rx.finditer(flat):
                name = m.group(1).strip()
                if not NOT_A_PERSON.search(name) and 2 <= len(name.split()) <= 4:
                    return name, label
    return "", ""


ADDR_RX = re.compile(r"\b([A-Z][a-zA-Z.\s]{2,30}?),\s*(A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b\.?\s*(\d{5})?")


def jsonld(s):
    out = []
    for tag in s.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        out.extend(i for i in items if isinstance(i, dict))
    return out


def city_state(s, text):
    for item in jsonld(s):
        a = item.get("address")
        if isinstance(a, dict) and a.get("addressLocality"):
            return a.get("addressLocality", "").strip(), (a.get("addressRegion") or "").strip()
    for m in ADDR_RX.finditer(text or ""):
        city = m.group(1).strip().split("\n")[-1].strip()
        if len(city) >= 3 and not re.search(r"\d", city):
            return city, m.group(2)
    return "", ""


def business_name(s, domain):
    og = s.find("meta", property="og:site_name")
    if og and og.get("content", "").strip():
        return og["content"].strip()
    for item in jsonld(s):
        if item.get("name") and str(item.get("@type", "")) not in ("WebSite", "WebPage", "ImageObject", "BreadcrumbList"):
            return str(item["name"]).strip()
    title = (s.title.string or "").strip() if s.title and s.title.string else ""
    if title:
        parts = [p.strip() for p in re.split(r"\s[|\-–—:]\s", title) if p.strip()]
        for p in parts:  # first segment that looks like a name, not a trade word or a place
            generic = re.fullmatch(r"(?i)(home|welcome|hvac|roofing|plumbing|electrician|electrical|"
                                   r"heating(?: & | and )?(?:air|cooling)?|tree service|contractor)s?", p)
            place = ADDR_RX.fullmatch(p) or re.fullmatch(r"[A-Za-z .]+,\s*[A-Z]{2}", p)
            if not generic and not place and len(p) >= 4:
                return p
    return domain


TRADES = [
    ("Roofing", r"roof"),
    ("Plumbing", r"plumb|drain|water heater|sewer"),
    ("HVAC", r"hvac|heating|air condition|furnace|heat pump|cooling"),
    ("Tree Service", r"tree (?:service|removal|trimming|care)|arborist|stump"),
    ("Electrical", r"electric(?:ian|al)"),
]
OTHER_TRADES = [
    ("Gutters", r"gutter"), ("Siding", r"siding"), ("Painting", r"painting|painter"),
    ("Concrete", r"concrete|paving|asphalt"), ("Landscaping", r"landscap|lawn"),
    ("Pest Control", r"pest|termite|exterminat"), ("Garage Doors", r"garage door"),
    ("Fencing", r"fenc"), ("Remodeling", r"remodel|renovat|kitchen|bath"),
    ("Pressure Washing", r"pressure wash|power wash|soft wash"), ("Septic", r"septic"),
    ("Pools", r"pool"), ("Flooring", r"floor"), ("Windows/Doors", r"window|door"),
    ("Foundation/Waterproofing", r"foundation|waterproof|crawl ?space"),
    ("General Contractor", r"contractor|construction|builder"),
]


def trade(s, text):
    head = " ".join(filter(None, [
        s.title.string if s.title and s.title.string else "",
        (s.find("meta", attrs={"name": "description"}) or {}).get("content", "") if s.find("meta", attrs={"name": "description"}) else "",
        " ".join(h.get_text(" ") for h in s.find_all(["h1", "h2"])[:6]),
    ])).lower()
    body = (text or "").lower()
    def best(table):
        scores = [(len(re.findall(rx, head)) * 5 + len(re.findall(rx, body)), name) for name, rx in table]
        scores.sort(reverse=True)
        return scores[0] if scores and scores[0][0] > 0 else (0, "")
    p = best(TRADES)
    if p[0] >= 3:
        return p[1]
    o = best(OTHER_TRADES)
    return p[1] if p[0] >= o[0] and p[1] else o[1]


COPYRIGHT_RX = re.compile(r"(?:©|&copy;|copyright)\s*(?:\D{0,15})((?:19|20)\d{2})(?:\s*[-–]\s*((?:19|20)\d{2}))?", re.I)


def copyright_year(text):
    years = []
    for m in COPYRIGHT_RX.finditer(text or ""):
        years += [int(y) for y in m.groups() if y]
    return max(years) if years else None


DATED_FILE_RX = re.compile(r"((?:20)\d{2})[-_+]?(0[1-9]|1[0-2])[-_+]?(0[1-9]|[12]\d|3[01])")


def image_filename_dates(html):
    """Dates embedded in Hibu CDN image filenames (e.g. 'Screen Shot 2024-10-04'). Hints only."""
    out = set()
    for url in re.findall(r"le-cdn\.hibuwebsites\.com/[^\"'\s)]+", html or ""):
        name = url.rsplit("/", 1)[-1]
        for m in DATED_FILE_RX.finditer(name):
            try:
                out.add(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
            except ValueError:
                pass
    return sorted(out)


def seo_notes(s, html, final_url, sitemap_pages, has_robots):
    """Only things visible in the page or its public files."""
    notes = []
    title = (s.title.string or "").strip() if s.title and s.title.string else ""
    if not title:
        notes.append("no <title>")
    elif len(title) > 65:
        notes.append(f"title too long ({len(title)} chars)")
    elif len(title) < 20:
        notes.append(f"title very short ({len(title)} chars)")
    md = s.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if not md or not md.get("content", "").strip():
        notes.append("no meta description")
    elif len(md["content"]) > 165:
        notes.append("meta description over 165 chars")
    h1 = s.find_all("h1")
    if not h1:
        notes.append("no H1")
    elif len(h1) > 1:
        notes.append(f"{len(h1)} H1 tags")
    types = " ".join(str(i.get("@type", "")) for i in jsonld(s))
    if not types:
        notes.append("no schema.org JSON-LD")
    elif not re.search(r"LocalBusiness|Contractor|Plumber|Electrician|HVAC|HomeAndConstruction|RoofingContractor", types):
        notes.append(f"schema present but no LocalBusiness type ({types[:60]})")
    if not s.find("link", rel=lambda v: v and "canonical" in v):
        notes.append("no canonical tag")
    if not s.find("meta", property=re.compile("^og:")):
        notes.append("no Open Graph tags")
    if not s.find("meta", attrs={"name": "viewport"}):
        notes.append("no mobile viewport tag")
    imgs = s.find_all("img")
    missing_alt = [i for i in imgs if not (i.get("alt") or "").strip()]
    if imgs and missing_alt:
        notes.append(f"{len(missing_alt)}/{len(imgs)} images missing alt text")
    if final_url.startswith("http://"):
        notes.append("not served over HTTPS")
    if not re.search(r'href="[^"]*/(?:blog|news|articles)', html or "", re.I):
        notes.append("no blog/news section linked")
    if sitemap_pages is None:
        notes.append("no sitemap.xml")
    if not has_robots:
        notes.append("no robots.txt")
    if re.search(r'name="keywords"', html or "", re.I):
        notes.append("uses legacy meta keywords tag")
    return notes


OWNER_OP_RX = re.compile(r"family[- ]owned|owner[- ]operated|locally owned|owned and operated|small business", re.I)
GATEKEEPER_RX = re.compile(r"\b(?:our (?:\w+ )?(?:locations|branches|offices)|independently owned franchise|franchise|dispatchers?|call center|customer service (?:team|representatives?)|\d{2,}\+? (?:technicians|employees|trucks|team members))\b", re.I)


def gatekeeper_notes(text, owner, sitemap_pages):
    reasons, risk = [], 0
    if OWNER_OP_RX.search(text or ""):
        reasons.append("owner-operated/family-owned language")
        risk -= 1
    if owner:
        reasons.append("owner named on site")
        risk -= 1
    g = GATEKEEPER_RX.findall(text or "")
    if g:
        reasons.append("mentions " + ", ".join(sorted(set(x.lower() for x in g))[:3]))
        risk += 1
    verdict = "likely owner-operated" if risk < 0 else ("possible gatekeeper" if risk > 0 else "unclear")
    return verdict + (": " + "; ".join(reasons) if reasons else "")


US_STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
             "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
             "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana",
             "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
             "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
             "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
             "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
             "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
             "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
             "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}
_ABBR_IN_ADDRESS = re.compile(r",\s*([A-Z]{2})\.?\s+\d{5}\b|,\s*([A-Z]{2})\b(?![A-Za-z])")


def state_check(want, texts):
    """Is the business in the searched state? want: "NC" or "North Carolina"; texts: visible text
    of the pages loaded. Returns "yes" (the state appears in an address or by name), "no" (only
    other states' addresses appear) or "unknown" (no address found)."""
    want = (want or "").strip()
    abbr = want.upper() if want.upper() in US_STATES else next(
        (a for a, n in US_STATES.items() if n.lower() == want.lower()), "")
    if not abbr:
        return "unknown"
    name = US_STATES[abbr]
    # addresses first ("Tampa, FL 33602"): a page can mention other states in passing
    seen = {m.group(1) or m.group(2) for t in texts for m in _ABBR_IN_ADDRESS.finditer(t or "")} & set(US_STATES)
    if abbr in seen:
        return "yes"
    if seen:
        return "no"
    if any(re.search(r"\b" + re.escape(name) + r"\b", t or "", re.I) for t in texts):
        return "yes"
    # only other states written out by name; "Washington", "Georgia" and "Indiana" are also
    # common street and place words, so they alone do not decide it
    others = {a for a, n in US_STATES.items() if a != abbr and any(
        re.search(r"\b" + re.escape(n) + r"\b", t or "") for t in texts)}
    return "no" if others - {"WA", "GA", "IN"} else "unknown"
