import html as htmllib
import json
import re
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data.json"
IST = timezone(timedelta(hours=5, minutes=30))

# Fallback sites, used only if Alphave has no GMP for an IPO. {slug} is the IPO name in lowercase with hyphens.
FALLBACK_SOURCES = [
    ("gmpwala.in", ["https://gmpwala.in/ipo/{slug}"]),
    ("ipomaster.net", ["https://ipomaster.net/ipo/{slug}-ipo/gmp", "https://ipomaster.net/ipo/{slug}/gmp"]),
    ("ipo4u.in", ["https://www.ipo4u.in/ipo-grey-market/{slug}-gmp"]),
    ("gmptoday.in", ["https://gmptoday.in/ipo/{slug}/"]),
    ("ipowiz.in", ["https://www.ipowiz.in/ipo/gmp/{slug}-ipo", "https://www.ipowiz.in/ipo/gmp/{slug}"]),
    ("ipogyani.com", ["https://ipogyani.com/ipo/{slug}-ipo/gmp", "https://ipogyani.com/ipo/{slug}/gmp"]),
    ("gmponipo.com", ["https://gmponipo.com/ipo/{slug}-limited", "https://gmponipo.com/ipo/{slug}"]),
    ("theipolist.in", ["https://theipolist.in/ipo-details/{slug}"]),
]

# Alphave: GMP history and day-wise subscription for every issue
ALPHAVE_GMP_PAGE = "https://www.alphave.in/ipo/{slug}/gmp"
ALPHAVE_DETAIL_PAGE = "https://www.alphave.in/ipo/{slug}"
# Alphave's lists of open and upcoming issues, used to find new IPOs automatically
ALPHAVE_LIST_PAGES = ["https://www.alphave.in/ipo?tab=open", "https://www.alphave.in/ipo?tab=upcoming"]
MAX_NEW_PER_RUN = 25
# Listed-IPO tables on ipogyani.com carry each company's sector, used for listed, live and upcoming companies
SECTOR_PAGES = ["https://ipogyani.com/listed-ipo/2024", "https://ipogyani.com/listed-ipo/2025", "https://ipogyani.com/listed-ipo/2026"]
EXPECTED_PAGES = ["https://ipogyani.com/upcoming-ipo"] + [f"https://ipogyani.com/upcoming-ipo?page={n}" for n in range(1, 13)]
STALE_AFTER_HOURS = 2  # if Alphave's figure is older than this, look for a newer timestamped figure

# Company description and sector, shown when an IPO is opened on the dashboard. Add more companies here.
COMPANY_INFO = {
    "Oswal Cables": {
        "sector": "Electrical equipment · cables and conductors",
        "about": "Oswal Cables makes aluminium and copper conductors, power cables and building wires, founded in 1971 in Jaipur. Most of its sales go to power transmission and distribution.",
    },
    "Transline Technologies": {
        "sector": "Technology · surveillance and biometrics",
        "about": "Transline Technologies designs and runs video surveillance, biometric identity and AI software systems. Most of its revenue comes from government and public sector contracts.",
    },
    "Shriram Food Industry": {
        "sector": "Food processing · rice",
        "about": "Shriram Food Industry processes and exports non-basmati rice, including parboiled, white and broken rice and rice bran. It sells business to business, mainly to international buyers.",
    },
    "Conceptia Technologies": {
        "sector": "Engineering services · technology (SME)",
        "about": "Conceptia Technologies is a Bengaluru engineering technology company. It sells design software, ship and mechanical engineering services and skilled technical staff.",
    },
}

# Company information sources. Each one is read; the best business sentences from all of them are combined.
COMPANY_SOURCES = [
    "https://groww.in/ipo/{slug}-ipo",
    "https://www.indiainfoline.com/ipo/{slug}-ltd",
    "https://www.indmoney.com/ipo/{slug}-ipo",
    "https://www.angelone.in/ipo/{slug}-ipo",
    "https://hdfcsky.com/ipo/{slug}-ipo",
    "https://rupeezy.in/ipo/{slug}-ipo",
]
# Dhan's daily subscription pages publish the sHNI and bHNI split. The latest day comes first.
DHAN_DAY_PAGES = ["https://dhan.co/blog/ipo/{slug}-ipo-day-3/", "https://dhan.co/blog/ipo/{slug}-ipo-day-2/", "https://dhan.co/blog/ipo/{slug}-ipo-day-1/"]
# Sector labels: pages that state the sector directly (Upstox, Bajaj Finserv, ValueResearch-style wording)
SECTOR_SOURCES = [
    "https://upstox.com/ipo/{slug}-ipo/",
    "https://upstox.com/ipo/{slug}-limited-ipo/",
    "https://www.bajajfinserv.in/investments/{slug}-limited-ipo",
    "https://www.bajajfinserv.in/investments/{slug}-ipo",
]
SECTOR_STOP = r"(?=\s*(?:Price|Lot|Issue|Listing|IPO|Bid|Min|Market|Revenue|Open|Close|Industry|Shares|Face|$))"
BUSINESS_RE = re.compile(
    r"\b(manufactur|provid|engaged|specialis|operat|design|develop|serv|offer|produc|business|company|sells?|exports?|makes?|distribut|deliver|solutions?|founded|incorporated)\w*",
    re.I,
)
EXCLUDE_RE = re.compile(
    r"\b(IPO|allotment|subscri\w*|GMP|price band|listing|lot|demat|apply|application|risk|disclaimer|groww|SEBI|crore|cookies|Rs)\b|%|₹",
    re.I,
)

# IPOs added by hand from Chittorgarh's confirmed details. Update or add entries here.
MANUAL_IPOS = [
    {
        "name": "Nexa Defence (I)", "slug": "nexa-defence-i", "segment": "SME", "status": "upcoming",
        "priceLow": 119, "priceHigh": 125, "lot": 1000,
        "bidOpen": "2027-01-07", "bidClose": "2027-01-11", "listing": "2027-01-14", "allotment": "2027-01-12",
        "registrar": "Bigshare", "registrarUrl": "https://ipo.bigshareonline.com/IPO_Status.html",
        "sector": "Aerospace and defence · ground support equipment",
        "about": "Nexa Defence designs and makes ground support equipment, test rigs and test benches for aerospace and defence customers, from two plants in Panvel and Belavali, Maharashtra. The ₹42.05 crore issue is entirely fresh capital, and it lists on NSE SME.",
    },
]

# Companies that have filed papers but are missing from the Expected source. Add more here.
MANUAL_EXPECTED = []

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
}

NUM = r"(\d+(?:\.\d+)?)"
SUB_TOTAL_RE = re.compile(r"(?:subscribed|subscription|total)[^0-9]{0,30}?" + NUM + r"\s*(?:x|×|times)\b", re.I)
QIB_RE = re.compile(r"QIB[^0-9]{0,40}?" + NUM + r"\s*(?:x|×|times)", re.I)
NII_RE = re.compile(r"(?:sHNI|NII|HNI)[^0-9]{0,40}?" + NUM + r"\s*(?:x|×|times)", re.I)
RETAIL_RE = re.compile(r"(?:Retail|RII)[^0-9]{0,40}?" + NUM + r"\s*(?:x|×|times)", re.I)
IND_RE = re.compile(r"\bIND\b[^0-9]{0,40}?" + NUM + r"\s*(?:x|×|times)", re.I)
SNII_RE = re.compile(r"(?:sNII|sHNI|small HNI)[^\n]{0,60}?" + NUM + r"\s*(?:x|×|times)\b", re.I)
BNII_RE = re.compile(r"(?:bNII|bHNI|big HNI)[^\n]{0,60}?" + NUM + r"\s*(?:x|×|times)\b", re.I)
HISTORY_ROW_RE = re.compile(
    r'<time dateTime="([^"]+)".*?</time></td><td class="r">₹(?:<!-- -->)?(-?[\d.]+)</td>', re.S
)


def slugify(name):
    s = name.lower().replace("limited", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


_PAGE_CACHE = {}


def fetch(url):
    """Download a page once per run. A page that fails is remembered as failed, so it is not retried in the same run."""
    if url in _PAGE_CACHE:
        return _PAGE_CACHE[url]
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as r:
            page = r.read().decode("utf-8", errors="ignore") if r.status == 200 else None
    except Exception as e:
        print(f"  fetch failed {url}: {e}")
        page = None
    _PAGE_CACHE[url] = page
    return page


def page_text(page):
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", page))
    return re.sub(r"\s+", " ", text)


def is_same_ipo(name, page):
    """The IPO's name must be in the page title, so a page about other IPOs cannot be used."""
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    return bool(title) and name.lower() in htmllib.unescape(title.group(1)).lower()


def extract_gmp_fallback(page, text):
    m = re.search(r'"name":"Latest Grey Market Premium \(GMP\)","value":(-?\d+(?:\.\d+)?)', page)
    if m:
        return float(m.group(1))
    m = re.search(r"GMP[^.]{0,40}?(?:₹|Rs\.?|INR)\s*(-?\d+(?:\.\d+)?)", text, re.I)
    return float(m.group(1)) if m else None


def extract_subs_fallback(text):
    out = {}
    for key, rx in (("total", SUB_TOTAL_RE), ("qib", QIB_RE), ("nii", NII_RE), ("retail", RETAIL_RE), ("ind", IND_RE)):
        m = rx.search(text)
        if m and 0 < float(m.group(1)) < 2000:
            out[key] = float(m.group(1))
    return out


def parse_history(page):
    """Alphave's GMP history: every change with its exact time, newest first."""
    i = page.find('class="id-gmph-t"')
    if i < 0:
        return []
    end = page.find("</table>", i)
    segment = page[i:end] if end > i else page[i:]
    return [{"t": t, "gmp": float(g)} for t, g in HISTORY_ROW_RE.findall(segment)]


def parse_subscription(page):
    """Alphave's day-wise subscription table. Returns the latest day's figures."""
    i = page.find("Subscription history")
    if i < 0:
        return None
    start = page.find("<table", i)
    end = page.find("</table>", start)
    if start < 0 or end < 0:
        return None
    table = page[start:end]
    headers = [re.sub(r"<[^>]+>", "", h).strip().lower() for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
    rows = re.findall(r"<tr>(.*?)</tr>", table, re.S)
    if len(rows) < 2:
        return None
    cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", rows[-1], re.S)]
    if len(cells) != len(headers):
        return None
    result = {}
    for head, cell in zip(headers, cells):
        m = re.search(r"(\d+(?:\.\d+)?)", cell)
        if not m:
            continue
        value = float(m.group(1))
        if head == "total":
            result["total"] = value
        elif head == "qib":
            result["qib"] = value
        elif head == "nii":
            result["nii"] = value
        elif head in ("retail", "rii"):
            result["retail"] = value
        elif head == "ind":
            result["ind"] = value
    return result or None


HNI_LABEL_SPLIT_RE = re.compile(r"(?i)sNII|bNII|QIB|Retail|RII|Total|Non-Institutional|NII")
SNII_LABEL_RE = re.compile(r"(?i)(?:sNII|small HNI)")
BNII_LABEL_RE = re.compile(r"(?i)(?:bNII|big HNI)")


def latest_day_value(text, label_re):
    """The latest day's figure for one category. Tables list Day 1, Day 2, ... then Total, so take the value before Total.
    A figure counts only if it has an 'x' or a decimal point, so amounts such as ₹10 lakh or 16,19,150 shares are skipped."""
    m = label_re.search(text)
    if not m:
        return None
    window = text[m.end():m.end() + 140]
    window = HNI_LABEL_SPLIT_RE.split(window)[0]  # stop at the next category
    values = []
    for num, times in re.findall(r"(\d+(?:\.\d+)?)(?!\s*lakh)\s*(x|×)?", window, re.I):
        if (times or "." in num) and 0 < float(num) < 2000:
            values.append(float(num))
    if not values:
        return None
    return values[-2] if len(values) >= 2 else values[0]


def extract_hni_split(text):
    """sHNI (up to ₹10 lakh) and bHNI (above ₹10 lakh) figures for the latest day, when a page states them."""
    out = {}
    snii = latest_day_value(text, SNII_LABEL_RE)
    bnii = latest_day_value(text, BNII_LABEL_RE)
    if snii is not None:
        out["snii"] = snii
    if bnii is not None:
        out["bnii"] = bnii
    return out


def fill_hni_split(ipo, alphave_page):
    """Collect sHNI and bHNI from Alphave and the company pages, then keep the first figure found in priority order."""
    slug = ipo.get("slug") or slugify(ipo["name"])
    found = {"snii": [], "bnii": []}
    sources = ([alphave_page] if alphave_page else [])
    sources += [fetch(t.format(slug=slug)) for t in DHAN_DAY_PAGES]
    sources += [fetch(t.format(slug=slug)) for t in COMPANY_SOURCES]
    for page in sources:
        if not page:
            continue
        split = extract_hni_split(page_text(page))
        for key in ("snii", "bnii"):
            if key in split:
                found[key].append(split[key])
    result = {}
    for key in ("snii", "bnii"):
        if found[key]:
            result[key] = found[key][0]
    return result


def parse_gmp_asof(page):
    """Alphave states when it last confirmed the current GMP, e.g. '₹2.75 as of 30 Dec, 2:15 pm'."""
    m = re.search(r"₹[\d.]+ as of (\d{1,2} [A-Za-z]{3}),? (\d{1,2}:\d{2} ?[ap]m)", page, re.I)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)} {datetime.now(IST).year} {m.group(2).replace(' ', '').upper()}", "%d %b %Y %I:%M%p")
    except ValueError:
        return None
    return dt.replace(tzinfo=IST).astimezone(timezone.utc).isoformat(timespec="seconds")


# Indian IPO registrars: (name shown on the dashboard, text that identifies it, status page).
# Status pages are the registrars' own IPO allotment pages where known, otherwise their home pages.
REGISTRARS = [
    ("Bigshare", r"big\s?share", "https://ipo.bigshareonline.com/IPO_Status.html"),
    ("KFin Technologies", r"k\s?fin(?:tech\w*)?", "https://ipostatus.kfintech.com/"),
    ("Link Intime", r"link\s?intime|mufg\s?intime|linkintime", "https://linkintime.co.in/Initial_Resp_Up.html"),
    ("Skyline Financial", r"skyline", "https://www.skylinerta.com/ipo.php"),
    ("Integrated Registry", r"integrated\s+registry|integrated\s+registry\s+management|integratedindia", "https://www.integratedindia.in/"),
    ("MAS Services", r"mas\s+services|masserv", "https://www.masserv.com/"),
    ("Cameo Corporate", r"cameo\s+corporate|cameo", "https://cameoindia.com/"),
    ("Maashitla Securities", r"maashitla", "https://www.maashitla.com/"),
    ("Purva Sharegistry", r"purva\s+share\w*", "https://www.purvashare.com/investor-service/ipo-query"),
    ("Alankit Assignments", r"alankit", "https://www.alankit.com/"),
    ("Beetal Financial", r"beetal", "https://www.beetalfinancial.com/"),
    ("Sharepro Services", r"sharepro", "https://www.shareproservices.com/"),
]


def parse_registrar(page):
    """The allotment registrar named on Alphave's page, e.g. 'Check allotment · Bigshare'."""
    m = re.search(r"Check allotment\s*[·•]\s*([A-Za-z][A-Za-z ]{1,30}?)\s*(?:↗|$|\s[A-Z][a-z]+ )", page_text(page))
    if not m:
        return None, None
    name = m.group(1).strip()
    for display, pattern, url in REGISTRARS:
        if re.search(pattern, name, re.I):
            return display, url
    return name, None


# Chittorgarh lists every IPO with a link to its detail page, which names the registrar
CHITTOR_LIST_PAGES = [
    "https://www.chittorgarh.com/report/ipo-in-india-list-main-board-sme/82/sme/",
    "https://www.chittorgarh.com/report/ipo-in-india-list-main-board-sme/82/mainboard/",
]
CHITTOR_LINK_RE = re.compile(r"https://www\.chittorgarh\.com/ipo/([a-z0-9-]+)/(\d+)/")


def find_registrar(ipo, slug, pages):
    """Find the allotment registrar on the given pages. A known registrar name must sit close to the word 'registrar'."""
    for page in pages:
        if not page:
            continue
        text = page_text(page)
        for m in re.finditer(r"registrar", text, re.I):
            window = text[max(0, m.start() - 80):m.end() + 80]
            for display, pattern, url in REGISTRARS:
                if re.search(pattern, window, re.I):
                    return display, url
    return None, None


def check_due(ipo, field, now_utc):
    """True if the IPO has never been checked for this field, or the last check was more than a day ago."""
    last = ipo.get(field)
    if not last:
        return True
    return (datetime.fromisoformat(now_utc) - datetime.fromisoformat(last)).total_seconds() > 24 * 3600


def registrar_check_due(ipo, now_utc):
    """Look again for a registrar if none is known yet, at most once a day."""
    return check_due(ipo, "registrarCheckedAt", now_utc)


# Chittorgarh detail pages for IPOs that its current lists do not show
CHITTOR_EXTRA_PAGES = {
    "conceptiatechnologies": "https://www.chittorgarh.com/ipo/conceptia-technologies-ipo/3330/",
    "maharajapolyfab": "https://www.chittorgarh.com/ipo/maharaja-polyfab-ipo/3263/",
    "utazzoservices": "https://www.chittorgarh.com/ipo/utazzo-services-ipo/3147/",
}


def chittor_detail_urls():
    """IPO name key -> Chittorgarh detail page, read from Chittorgarh's mainboard and SME lists."""
    found = {}
    for url in CHITTOR_LIST_PAGES:
        page = fetch(url)
        if not page:
            continue
        for slug, ipo_id in CHITTOR_LINK_RE.findall(page):
            key = norm_name(re.sub(r"-ipo$", "", slug))
            found.setdefault(key, f"https://www.chittorgarh.com/ipo/{slug}/{ipo_id}/")
    found.update(CHITTOR_EXTRA_PAGES)
    print(f"Chittorgarh detail pages found: {len(found)}")
    return found


ISSUE_SIZE_RE = re.compile(r"issue size[^0-9]{0,25}(?:₹|Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)\s*(?:Cr\b|crore|Crores)", re.I)


def issue_size_from_page(page, name):
    """Issue size in ₹ crore stated on one page, if the page is about this IPO."""
    if not page or not is_same_ipo(name, page):
        return None
    m = ISSUE_SIZE_RE.search(page_text(page))
    if not m:
        return None
    value = float(m.group(1).replace(",", ""))
    return value if 0 < value < 100000 else None


def find_issue_size(ipo, slug, alphave_page):
    """Try several sources in turn. Returns (size in crore, source name) from the first one that states it."""
    chittor = chittor_urls_cache.get(norm_name(slug))
    sources = [("Alphave", alphave_page)]
    if chittor:
        sources.append(("Chittorgarh", fetch(chittor)))
    for template in COMPANY_SOURCES + SECTOR_SOURCES:
        url = template.format(slug=slug)
        sources.append((url.split("/")[2].replace("www.", ""), fetch(url)))
    for source_name, page in sources:
        size = issue_size_from_page(page, ipo["name"])
        if size is not None:
            return size, source_name
    return None, None


chittor_urls_cache = {}


def parse_issue_size(page):
    """Issue size in ₹ crore, e.g. 'Issue size ₹429.07 Cr' on Alphave's page."""
    m = re.search(r"Issue size[^0-9]{0,10}₹?\s*([\d,]+(?:\.\d+)?)\s*Cr", page_text(page), re.I)
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


# Financials: eight sources, read in this order. Each figure is taken from the first source that states it.
FINANCIAL_SOURCES = [
    ("Chittorgarh", None),
    ("Groww", "https://groww.in/ipo/{slug}-ipo"),
    ("INDmoney", "https://www.indmoney.com/ipo/{slug}-ipo"),
    ("Angel One", "https://www.angelone.in/ipo/{slug}-ipo"),
    ("IIFL", "https://www.indiainfoline.com/ipo/{slug}-ltd"),
    ("HDFC Sky", "https://hdfcsky.com/ipo/{slug}-ipo"),
    ("Motilal Oswal", "https://www.motilaloswal.com/ipos/{slug}-ltd"),
    ("Kotak Neo", "https://www.kotakneo.com/ipo/{slug}-ipo/"),
]
FIN_PATTERNS = {
    "revenue": r"(?:revenue from operations|total revenue|revenue)[^0-9₹]{0,40}₹?\s*([\d,]+(?:\.\d+)?)\s*(?:Cr\b|crore|Crores)",
    "pat": r"(?:profit after tax|net profit|PAT)[^0-9₹\-]{0,40}₹?\s*(-?[\d,]+(?:\.\d+)?)\s*(?:Cr\b|crore|Crores)",
    "netWorth": r"net worth[^0-9₹]{0,40}₹?\s*([\d,]+(?:\.\d+)?)\s*(?:Cr\b|crore|Crores)",
    "pe": r"(?:P/E|price to earnings|P/E ratio)[^0-9]{0,30}([\d.]+)",
}


def financials_from_page(page, name):
    """Revenue, PAT, net worth and P/E stated on one page, if it is about this IPO."""
    if not page or not is_same_ipo(name, page):
        return {}
    text = page_text(re.sub(r"<title>.*?</title>", " ", page, flags=re.S))
    out = {}
    for key, pattern in FIN_PATTERNS.items():
        m = re.search(pattern, text, re.I)
        if m:
            try:
                out[key] = float(m.group(1).replace(",", ""))
            except ValueError:
                pass
    return out


def fill_financials(ipo, slug, chittor_url):
    """Fill each financial figure from the first source that states it."""
    found, sources_used = {}, {}
    for source_name, template in FINANCIAL_SOURCES:
        url = chittor_url if template is None else (template.format(slug=slug) if template else None)
        if not url:
            continue
        values = financials_from_page(fetch(url), ipo["name"])
        for key, value in values.items():
            if key not in found:
                found[key] = value
                sources_used[key] = source_name
    if found:
        ipo["financials"] = found
        ipo["financialsSources"] = sources_used
        print(f"{ipo['name']}: financials {found} from {sorted(set(sources_used.values()))}")
    return found


DAY_PAGES = [
    "https://dhan.co/blog/ipo/{slug}-ipo-day-{day}/",
    "https://lemonn.co.in/blog/ipo/{slug}-ipo-day-{day}-subscription-status/",
]
DAY_QIB_RE = re.compile(r"\bQIB\b", re.I)
DAY_NII_RE = re.compile(r"\bNII\b|Non-Institutional", re.I)
DAY_RETAIL_RE = re.compile(r"\bRetail\b", re.I)
DAY_TOTAL_RE = re.compile(r"\bTotal\b", re.I)


def parse_alphave_days(page):
    """Every bidding day on Alphave's page: Day number, QIB, NII, Retail and Total.
    Uses the same cell layout as the overall subscription figures, which is known to match the live page."""
    i = page.find("Subscription history")
    if i < 0:
        return []
    start = page.find("<table", i)
    end = page.find("</table>", start)
    if start < 0 or end < 0:
        return []
    table = page[start:end]
    headers = [re.sub(r"<[^>]+>", "", h).strip().lower() for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
    days = []
    rows = re.findall(r"<tr>(.*?)</tr>", table, re.S)[1:]
    for position, row in enumerate(rows, start=1):
        cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) != len(headers):
            continue
        day_m = re.search(r"Day\s*(\d)", " ".join(cells), re.I)
        day_number = int(day_m.group(1)) if day_m else position  # rows are listed day by day
        entry = {"day": day_number, "source": "Alphave"}
        for head, cell in zip(headers, cells):
            if head not in ("qib", "nii", "retail", "total"):
                continue
            m = re.search(r"(\d+(?:\.\d+)?)", cell)
            if m:
                entry[head] = float(m.group(1))
        if "total" in entry:
            days.append(entry)
    return days


def parse_day_page(page, day, source):
    """One day's figures from a day-wise article: the value before Total in each category column."""
    text = page_text(page)
    entry = {"day": day, "source": source}
    for key, label_re in (("qib", DAY_QIB_RE), ("nii", DAY_NII_RE), ("retail", DAY_RETAIL_RE), ("total", DAY_TOTAL_RE)):
        value = latest_day_value(text, label_re)
        if value is not None:
            entry[key] = value
    return entry if "total" in entry else None


HDFC_DAY_ARTICLES = [
    "https://hdfcsky.com/news/{slug}-ipo-subscription-status-day-3",
    "https://hdfcsky.com/news/{slug}-ipo-subscription-status-day-2",
    "https://hdfcsky.com/news/{slug}-ipo-subscription-status-day-1",
]


def parse_hdfc_days(page):
    """Day rows from HDFC Sky's subscription article: a date column, then NII, Individual (retail) and Total."""
    header = None
    days = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]
        if not cells:
            continue
        if header is None and any(re.search(r"nii|individual|total", c, re.I) for c in cells):
            header = [c.lower() for c in cells]
            continue
        day_m = re.search(r"Day\s*(\d)", cells[0], re.I)
        if not day_m or header is None:
            continue
        values = [float(v) for c in cells[1:] for v in re.findall(r"(\d+(?:\.\d+)?)\s*×?x?", c)]
        entry = {"day": int(day_m.group(1)), "source": "HDFC Sky"}
        names = []
        for h in header[1:]:
            if "qib" in h:
                names.append("qib")
            elif "nii" in h:
                names.append("nii")
            elif "individual" in h or "retail" in h:
                names.append("retail")
            elif "total" in h:
                names.append("total")
            else:
                names.append(None)
        for name_, value in zip(names, values):
            if name_:
                entry[name_] = value
        if "total" in entry:
            days.append(entry)
    return days


def parse_hdfc_text_days(page):
    """Fallback: day lines written as text, e.g. 'December 22, 2026 (Day 1) 0.33x 0.40x 0.36x' (NII, individual, total)."""
    text = page_text(page)
    days = []
    for m in re.finditer(r"Day\s*(\d)\)?\s*(\d+(?:\.\d+)?)\s*×?x?\s*(\d+(?:\.\d+)?)\s*×?x?\s*(\d+(?:\.\d+)?)\s*×?x?", text, re.I):
        days.append({
            "day": int(m.group(1)), "source": "HDFC Sky",
            "nii": float(m.group(2)), "retail": float(m.group(3)), "total": float(m.group(4)),
        })
    return days


IPOGYANI_SUB_PAGES = [
    "https://ipogyani.com/ipo/{slug}/subscription",
    "https://ipogyani.com/ipo/{slug}-ipo/subscription",
]


def column_key(header):
    """Which figure a table column holds, e.g. 'QIB (Ex Anchor)' -> qib. Sub-categories such as bNII and sNII are not NII."""
    h = header.strip().lower()
    if "qib" in h:
        return "qib"
    if re.fullmatch(r"nii(\s*\(.*\))?", h):
        return "nii"
    if "retail" in h or "individual" in h or h == "rii":
        return "retail"
    if "total" in h:
        return "total"
    return None


def parse_day_table(page, source):
    """Day rows from any table on a subscription page, with each column matched by its heading."""
    days = []
    for table in re.findall(r"<table.*?</table>", page, re.S):
        headers = [re.sub(r"<[^>]+>|<!-- -->", "", h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
        if not headers:
            continue
        keys = [column_key(h) for h in headers]
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)[1:]:
            cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            if len(cells) != len(headers):
                continue
            day_m = re.search(r"Day\s*(\d)", " ".join(cells), re.I)
            if not day_m and cells[0].isdigit() and len(cells[0]) == 1:
                day_m = re.match(r"(\d)", cells[0])
            if not day_m:
                continue
            entry = {"day": int(day_m.group(1)), "source": source}
            for key, cell in zip(keys, cells):
                if key is None:
                    continue
                m = re.search(r"(\d+(?:\.\d+)?)", cell)
                if m:
                    entry[key] = float(m.group(1))
            if "total" in entry:
                days.append(entry)
    return days


def days_need_refresh(ipo, now_utc):
    """Re-read day-wise figures on every run while any day is missing its QIB (or no days exist).
    Once complete, re-read at most once a day while bidding is live."""
    days = ipo.get("subsDays") or []
    if not days or any("qib" not in d for d in days):
        return True
    if ipo.get("status") == "live":
        return check_due(ipo, "subsDaysCheckedAt", now_utc)
    return False


def subscription_days(ipo, slug, alphave_page):
    """Day-wise subscription for one IPO. Each figure is taken from the first source that states it for that day."""
    sources = []
    if alphave_page:
        sources.append(parse_alphave_days(alphave_page))
    for template in IPOGYANI_SUB_PAGES:
        page = fetch(template.format(slug=slug))
        if page and is_same_ipo(ipo["name"], page):
            rows = parse_day_table(page, "ipogyani")
            if rows:
                sources.append(rows)
    chittor_detail = chittor_urls_cache.get(norm_name(slug))
    if chittor_detail:
        chittor_sub = re.sub(r"/ipo/", "/ipo_subscription/", chittor_detail)
        page = fetch(chittor_sub)
        if page and is_same_ipo(ipo["name"], page):
            rows = parse_day_table(page, "Chittorgarh")
            if rows:
                sources.append(rows)
    for template in HDFC_DAY_ARTICLES:
        page = fetch(template.format(slug=slug))
        if page and is_same_ipo(ipo["name"], page):
            rows = parse_hdfc_days(page) or parse_hdfc_text_days(page)
            if rows:
                sources.append(rows)
    for day in (1, 2, 3):
        for template in DAY_PAGES:
            page = fetch(template.format(slug=slug, day=day))
            if page and is_same_ipo(ipo["name"], page):
                entry = parse_day_page(page, day, template.split("/")[2].replace("www.", ""))
                if entry:
                    sources.append([entry])
                break
    summary = ", ".join(f"{x[0]['source']} {len(x)} days" for x in sources if x) or "no source"
    print(f"  {ipo['name']}: day-wise sources: {summary}")
    merged = {}
    for source_days in sources:
        for entry in source_days:
            day = merged.setdefault(entry["day"], {"day": entry["day"], "source": entry["source"]})
            for key in ("qib", "nii", "retail", "total"):
                if key in entry and key not in day:
                    day[key] = entry[key]
                    if entry["source"] != day["source"] and "," not in day["source"]:
                        day["source"] = f"{day['source']}, {entry['source']}"
    return [merged[d] for d in sorted(merged) if "total" in merged[d]]


def parse_listing_price(page):
    """The price the shares listed at, when Alphave's page shows it."""
    m = re.search(r"Listing price[^0-9]{0,20}(\d+(?:\.\d+)?)", page_text(page), re.I)
    return float(m.group(1)) if m else None


def to_utc_iso(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="seconds")


def merge_history(existing, new_points):
    """Combine stored history with new points, one entry per time, oldest first."""
    by_time = {}
    for p in list(existing) + list(new_points):
        by_time.setdefault(to_utc_iso(p["t"]), p["gmp"])
    return [{"t": t, "gmp": g} for t, g in sorted(by_time.items())]


def iso_from(text, default_year=None):
    """'28 Dec 2026' -> '2026-12-28'. A date with no year is read in the year that puts it nearest today (so 4 Jan in December means next year)."""
    text = text.strip()
    if re.search(r"\d{4}$", text):
        try:
            return datetime.strptime(text, "%d %b %Y").date().isoformat()
        except ValueError:
            return None
    if not default_year:
        return None
    try:
        day = datetime.strptime(f"{text} {default_year}", "%d %b %Y").date()
    except ValueError:
        return None
    today = datetime.now(IST).date()
    if (today - day).days > 180:
        day = day.replace(year=day.year + 1)
    elif (day - today).days > 180:
        day = day.replace(year=day.year - 1)
    return day.isoformat()


def parse_detail_page(page, slug):
    """Read name, segment, price band, lot size and dates from an IPO's Alphave page."""
    text = page_text(page)
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    name = htmllib.unescape(title.group(1)).split(" IPO")[0].strip() if title else ""
    if not name:
        name = slug.replace("-", " ").title()
    year = datetime.now(IST).year

    m = re.search(r"\b(Mainboard|SME)\b\s*(?:Open now|Upcoming|Bidding closed|Closed|Listed|Opens)", text)
    if m:
        segment = "SME" if m.group(1) == "SME" else "MAINBOARD"
    else:
        segment = "SME" if re.search(r"\bSME\b", text) and not re.search(r"\bMainboard\b", text) else "MAINBOARD"

    band = re.search(r"Price band[^0-9]{0,20}(\d+(?:\.\d+)?)\s*[–-]\s*(?:₹\s*)?(\d+(?:\.\d+)?)", text)
    lot = re.search(r"Lot size[^0-9]{0,20}(\d+)", text)
    dates = re.search(
        r"Bidding dates[^0-9]{0,20}(\d{1,2} \w{3}(?: \d{4})?)\s*[–-]\s*(\d{1,2} \w{3}(?: \d{4})?)", text
    )
    listing = re.search(r"Listing(?: date)?[^0-9]{0,30}(\d{1,2} \w{3}(?: \d{4})?)", text)
    allot = re.search(r"Allotment(?: date)?[^0-9]{0,30}(\d{1,2} \w{3}(?: \d{4})?)", text)

    if not band:
        return None  # price not announced yet
    return {
        "name": name,
        "slug": slug,
        "segment": segment,
        "priceLow": float(band.group(1)),
        "priceHigh": float(band.group(2)),
        "lot": int(lot.group(1)) if lot else None,
        "bidOpen": iso_from(dates.group(1), year) if dates else None,
        "bidClose": iso_from(dates.group(2), year) if dates else None,
        "listing": iso_from(listing.group(1), year) if listing else None,
        "allotment": iso_from(allot.group(1), year) if allot else None,
        "listPrice": parse_listing_price(page),
    }


def status_for(today_iso, bid_open, bid_close, listing):
    if listing and today_iso >= listing:
        return "listed"
    if bid_close and today_iso > bid_close:
        return "closed"
    if bid_open and today_iso >= bid_open:
        return "live"
    if not bid_open and not bid_close and listing:
        return "closed"  # bidding has finished, listing is still ahead
    return "upcoming"


def discover_slugs():
    found = []
    for url in ALPHAVE_LIST_PAGES:
        page = fetch(url)
        if page:
            found += re.findall(r"/ipo/([a-z0-9][a-z0-9-]*)", page)
    unique = []
    for slug in found:
        if slug not in unique and len(slug) > 3:
            unique.append(slug)
    return unique


def norm_name(name):
    """Name without punctuation or company suffixes, so one company matches across sites."""
    s = name.lower().replace("limited", "").replace("ltd", "").replace("pvt", "")
    return re.sub(r"[^a-z0-9]", "", s)


def parse_expected_table(page):
    """Rows of the 'Expected Soon' table: company name and segment."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]
        if len(cells) < 3:
            continue
        name, exchange = htmllib.unescape(cells[0]), cells[2].lower()
        if not name or name.lower() == "company" or exchange not in ("mainboard", "sme"):
            continue
        sector = htmllib.unescape(cells[1]) if len(cells) > 1 else ""
        out.append({"name": name, "segment": "SME" if exchange == "sme" else "MAINBOARD", "sector": sector})
    return out


def build_sector_map():
    """Company name -> sector, read from ipogyani's listed-IPO tables and its expected list."""
    sectors = {}
    for url in SECTOR_PAGES + EXPECTED_PAGES:
        page = fetch(url)
        if not page:
            continue
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            cells = [re.sub(r"<[^>]+>|<!-- -->", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]
            if len(cells) < 2:
                continue
            name, sector = htmllib.unescape(cells[0]), htmllib.unescape(cells[1])
            if not name or name.lower() == "company" or not sector or re.search(r"\d", sector):
                continue
            sectors.setdefault(norm_name(name), sector)
    print(f"Sectors known for {len(sectors)} companies")
    return sectors


def company_sentences(page, name):
    """Business sentences about this company from one page, best first."""
    if not is_same_ipo(name, page):
        return []
    text = page_text(re.sub(r"<title>.*?</title>", " ", page, flags=re.S))
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence = sentence.strip(" ;:-")
        if not (50 <= len(sentence) <= 350):
            continue
        if not BUSINESS_RE.search(sentence) or EXCLUDE_RE.search(sentence):
            continue
        if sentence not in out:
            out.append(sentence)
    return out


def fill_descriptions(data):
    """Combine the best business sentences from several sources for every IPO that has no description yet."""
    filled = 0
    for ipo in data["ipos"]:
        if ipo.get("about") or ipo.get("aboutChecked"):
            continue
        slug = ipo.get("slug") or slugify(ipo["name"])
        candidates, used = [], []
        for template in COMPANY_SOURCES:
            url = template.format(slug=slug)
            page = fetch(url)
            sentences = company_sentences(page, ipo["name"]) if page else []
            if sentences:
                used.append(url.split("/")[2])
                candidates += sentences
        ipo["aboutChecked"] = True
        if candidates:
            brand = ipo["name"].split()[0].lower()
            # Sentences that name the company come first, then the rest, keeping source order
            candidates.sort(key=lambda t: 0 if brand in t.lower() else 1)
            chosen = []
            for sentence in candidates:
                if sentence not in chosen:
                    chosen.append(sentence)
                if len(chosen) == 2:
                    break
            ipo["about"] = " ".join(chosen)
            ipo["aboutSources"] = used
            filled += 1
            print(f"{ipo['name']}: description from {', '.join(used)}")
        else:
            print(f"{ipo['name']}: no description found on {len(COMPANY_SOURCES)} sources")
    print(f"Descriptions added: {filled}")


def sector_from_page(page, name):
    """The sector a page states for this company, if any."""
    if not is_same_ipo(name, page):
        return None
    text = page_text(re.sub(r"<title>.*?</title>", " ", page, flags=re.S))
    patterns = [
        r"\bSector\s*([A-Z][A-Za-z&,/\- ]{2,40}?)" + SECTOR_STOP,
        r"falls into (?:the )?([A-Za-z&,/\- ]{3,50}?) (?:industry|sector)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            value = m.group(1).strip(" -,")
            if 3 <= len(value) <= 50:
                return value
    return None


def fill_sectors(data):
    """Read the sector from several sources for every IPO that has no sector yet."""
    filled = 0
    for ipo in data["ipos"]:
        if ipo.get("sector") or ipo.get("sectorChecked"):
            continue
        slug = ipo.get("slug") or slugify(ipo["name"])
        found = None
        for template in COMPANY_SOURCES + SECTOR_SOURCES:
            page = fetch(template.format(slug=slug))
            found = sector_from_page(page, ipo["name"]) if page else None
            if found:
                break
        ipo["sectorChecked"] = True
        if found:
            ipo["sector"] = found
            filled += 1
            print(f"{ipo['name']}: sector {found}")
        else:
            print(f"{ipo['name']}: no sector found on any source")
    print(f"Sectors added: {filled}")


def parse_day(day, month, year):
    """'28', 'Dec', '2026' -> '2026-12-28'. Accepts short and full month names."""
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(f"{day} {month} {year}", fmt).date().isoformat()
        except ValueError:
            continue
    return None


def bid_dates_from_page(page, name):
    """Bidding open and close dates stated on a company page, if any."""
    if not is_same_ipo(name, page):
        return None, None
    text = page_text(re.sub(r"<title>.*?</title>", " ", page, flags=re.S))
    # Most pages state the range as "28 Dec 2026 - 30 Dec 2026" or "28-Dec-2026 to 30-Dec-2026"
    rng = re.search(
        r"(\d{1,2})[ -]([A-Za-z]{3,9})[ -](\d{4})\s*(?:-|–|to)\s*(\d{1,2})[ -]([A-Za-z]{3,9})[ -](\d{4})", text
    )
    if rng:
        opened = parse_day(rng.group(1), rng.group(2), rng.group(3))
        closed = parse_day(rng.group(4), rng.group(5), rng.group(6))
        if opened and closed:
            return opened, closed
    # Otherwise, labelled dates such as "Issue open date 28 Dec 2026"
    year = datetime.now(IST).year
    open_m = re.search(r"(?:issue open date|ipo open date|open date|opening date|bid start|bidding start)[^0-9]{0,25}(\d{1,2}[ -]\w{3}(?:[ -]\d{4})?)", text, re.I)
    close_m = re.search(r"(?:issue close date|ipo close date|close date|closing date|bid end|bidding end)[^0-9]{0,25}(\d{1,2}[ -]\w{3}(?:[ -]\d{4})?)", text, re.I)
    return (iso_from(open_m.group(1).replace("-", " "), year) if open_m else None,
            iso_from(close_m.group(1).replace("-", " "), year) if close_m else None)


def fill_missing_bid_dates(data):
    """For IPOs whose Alphave page gave no bidding dates, take them from the company pages."""
    filled = 0
    for ipo in data["ipos"]:
        if ipo.get("status") == "expected" or (ipo.get("bidOpen") and ipo.get("bidClose")):
            continue
        slug = ipo.get("slug") or slugify(ipo["name"])
        for template in COMPANY_SOURCES + SECTOR_SOURCES:
            page = fetch(template.format(slug=slug))
            if not page:
                continue
            opened, closed = bid_dates_from_page(page, ipo["name"])
            if opened and closed:
                ipo["bidOpen"] = ipo.get("bidOpen") or opened
                ipo["bidClose"] = ipo.get("bidClose") or closed
                filled += 1
                print(f"{ipo['name']}: bidding dates {ipo['bidOpen']} to {ipo['bidClose']} from {template.split('/')[2]}")
                break
    print(f"Bidding dates filled for {filled} companies")


def add_expected(data, now_utc):
    """Add companies that have filed papers but have no dates yet, as 'expected'. Checked at most every 12 hours."""
    last = data.get("expectedCheckedAt")
    if last and (datetime.fromisoformat(now_utc) - datetime.fromisoformat(last)).total_seconds() < 12 * 3600:
        return
    data["expectedCheckedAt"] = now_utc
    seen = {norm_name(i["name"]) for i in data["ipos"]}
    added = 0
    for row in MANUAL_EXPECTED:
        key = norm_name(row["name"])
        if key and key not in seen:
            data["ipos"].append({
                "name": row["name"], "slug": slugify(row["name"]), "segment": row["segment"],
                "sector": row["sector"], "about": row["about"],
                "status": "expected", "priceLow": None, "priceHigh": None, "lot": None,
                "bidOpen": None, "bidClose": None, "listing": None, "allotment": None,
                "subs": {}, "gmp": None, "gmpUpdated": None, "gmpHistory": [],
            })
            seen.add(key)
            added += 1
    for url in EXPECTED_PAGES:
        page = fetch(url)
        if not page:
            continue
        for row in parse_expected_table(page):
            key = norm_name(row["name"])
            if not key or key in seen:
                continue
            data["ipos"].append({
                "name": row["name"], "slug": slugify(row["name"]), "segment": row["segment"], "sector": row.get("sector"), "about": None,
                "status": "expected", "priceLow": None, "priceHigh": None, "lot": None,
                "bidOpen": None, "bidClose": None, "listing": None, "allotment": None,
                "subs": {}, "gmp": None, "gmpUpdated": None, "gmpHistory": [],
            })
            seen.add(key)
            added += 1
    print(f"Expected IPOs added: {added}")


def apply_manual_ipos(data):
    """Put the hand-entered IPOs into the list, keeping any figures already collected for them."""
    for entry in MANUAL_IPOS:
        key = norm_name(entry["name"])
        ipo = next((i for i in data["ipos"] if norm_name(i["name"]) == key), None)
        if ipo is None:
            ipo = {"subs": {}, "gmp": None, "gmpUpdated": None, "gmpHistory": []}
            data["ipos"].append(ipo)
        ipo.update(entry)


def add_new_ipos(data, today_iso):
    known = {ipo.get("slug") or slugify(ipo["name"]) for ipo in data["ipos"]}
    added = 0
    for slug in discover_slugs():
        if slug in known:
            continue
        if added >= MAX_NEW_PER_RUN:
            break
        page = fetch(ALPHAVE_DETAIL_PAGE.format(slug=slug))
        if not page:
            continue
        info = parse_detail_page(page, slug)
        if not info:
            continue
        st = status_for(today_iso, info["bidOpen"], info["bidClose"], info["listing"])
        if st in ("closed", "listed"):
            continue  # only add issues that are upcoming or open
        entry = {
            "name": info["name"],
            "slug": info["slug"],
            "segment": info["segment"],
            "status": st,
            "priceLow": info["priceLow"],
            "priceHigh": info["priceHigh"],
            "lot": info["lot"],
            "bidOpen": info["bidOpen"],
            "bidClose": info["bidClose"],
            "listing": info["listing"],
            "allotment": info["allotment"],
            "subs": {},
            "gmp": None,
            "gmpUpdated": None,
            "gmpHistory": [],
        }
        match = next((i for i in data["ipos"] if i.get("status") == "expected" and norm_name(i["name"]) == norm_name(info["name"])), None)
        if match:
            entry["sector"] = match.get("sector")
            entry["about"] = match.get("about")
            match.update(entry)
            print(f"EXPECTED IPO now announced: {entry['name']} ({entry['segment']}, {st})")
        else:
            data["ipos"].append(entry)
        known.add(slug)
        added += 1
        print(f"NEW IPO added: {entry['name']} ({entry['segment']}, {st})")
    return added


def refresh_dates(data):
    """Keep bidding, listing, allotment dates and status in step with Alphave.
    Listed IPOs are only re-read while a date is still missing, so the run stays fast."""
    for ipo in data["ipos"]:
        if ipo.get("status") == "expected":
            continue
        if ipo.get("status") == "listed" and ipo.get("allotment") and ipo.get("listing") and ipo.get("listPrice") is not None:
            continue
        slug = ipo.get("slug") or slugify(ipo["name"])
        page = fetch(ALPHAVE_DETAIL_PAGE.format(slug=slug))
        info = parse_detail_page(page, slug) if page else None
        if not info:
            continue
        for key in ("bidOpen", "bidClose", "listing", "allotment"):
            if info[key] and info[key] != ipo.get(key):
                print(f"{ipo['name']}: {key} set to {info[key]} from Alphave")
                ipo[key] = info[key]
        if info.get("listPrice") is not None and ipo.get("listPrice") is None:
            ipo["listPrice"] = info["listPrice"]
            print(f"{ipo['name']}: listed at {info['listPrice']}")


def update_statuses(data, today_iso):
    for ipo in data["ipos"]:
        if ipo.get("status") == "listed" and ipo.get("listing"):
            continue
        if not ipo.get("bidOpen") and not ipo.get("bidClose") and not ipo.get("listing"):
            continue
        new_status = status_for(today_iso, ipo.get("bidOpen"), ipo.get("bidClose"), ipo.get("listing"))
        if new_status != ipo.get("status"):
            print(f"{ipo['name']}: status {ipo.get('status')} -> {new_status}")
            ipo["status"] = new_status


def fallback_gmp(ipo, slug, newer_than_iso):
    """Find a fallback site figure that is timestamped and newer than Alphave's figure. Returns the newest one."""
    best = None
    for source_name, templates in FALLBACK_SOURCES:
        for template in templates:
            page = fetch(template.format(slug=slug))
            if not page or not is_same_ipo(ipo["name"], page):
                continue
            asof = parse_gmp_asof(page)
            gmp = extract_gmp_fallback(page, page_text(page))
            if gmp is None or asof is None or asof <= newer_than_iso:
                continue
            if best is None or asof > best[2]:
                best = (gmp, source_name, asof)
            break
    return best


def main():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    now = datetime.now(IST).isoformat(timespec="seconds")
    now_utc = to_utc_iso(now)
    today_iso = datetime.now(IST).date().isoformat()

    for ipo in data["ipos"]:
        info = COMPANY_INFO.get(ipo["name"])
        if info:
            ipo["sector"] = info["sector"]
            ipo["about"] = info["about"]
        if ipo.get("status") == "expected":
            # Expected companies have no announced dates or prices. Clear any dates left over from earlier runs.
            for key in ("bidOpen", "bidClose", "listing", "allotment", "priceLow", "priceHigh", "lot"):
                ipo[key] = None

    if any(not i.get("sector") for i in data["ipos"]):
        sector_map = build_sector_map()
        for ipo in data["ipos"]:
            if not ipo.get("sector") and norm_name(ipo["name"]) in sector_map:
                ipo["sector"] = sector_map[norm_name(ipo["name"])]

    apply_manual_ipos(data)
    chittor_urls = chittor_detail_urls()
    chittor_urls_cache.update(chittor_urls)
    add_new_ipos(data, today_iso)
    add_expected(data, now_utc)
    fill_descriptions(data)
    fill_sectors(data)
    refresh_dates(data)
    fill_missing_bid_dates(data)
    update_statuses(data, today_iso)

    for ipo in data["ipos"]:
        try:
            if ipo.get("status") == "expected":
                continue  # expected issues have no figures yet
            is_listed = ipo.get("status") == "listed"
            slug = ipo.get("slug") or slugify(ipo["name"])

            # Primary source: Alphave, with timestamped GMP and day-wise subscription tables
            alphave_page = fetch(ALPHAVE_GMP_PAGE.format(slug=slug))
            if ipo.get("issueSize") is None and check_due(ipo, "issueSizeCheckedAt", now_utc):
                size, source_name = find_issue_size(ipo, slug, alphave_page)
                if size is not None:
                    ipo["issueSize"] = size
                    print(f"{ipo['name']}: issue size Rs {size} Cr from {source_name}")
                ipo["issueSizeCheckedAt"] = now_utc

            # Allotment registrar, needed for the status link. Checked once per IPO, for listed ones too.
            if not ipo.get("registrarUrl") and registrar_check_due(ipo, now_utc):
                pages = [alphave_page] + [fetch(t.format(slug=slug)) for t in COMPANY_SOURCES]
                detail_url = chittor_urls.get(norm_name(slug))
                if detail_url:
                    pages.append(fetch(detail_url))
                name, url = find_registrar(ipo, slug, pages)
                ipo["registrarCheckedAt"] = now_utc
                if name:
                    ipo["registrar"] = name
                    ipo["registrarUrl"] = url
                    print(f"{ipo['name']}: registrar {name}")

            if is_listed and ipo.get("gmpHistory") and not days_need_refresh(ipo, now_utc):
                continue  # listed figures, history and day-wise subscription are already recorded
            new_points = parse_history(alphave_page) if alphave_page else []
            alphave_subs = parse_subscription(alphave_page) if alphave_page else None

            if is_listed:
                # Listed: keep the final GMP and subscription as they are, but record the history and day-wise table once
                ipo["gmpHistory"] = merge_history(ipo.get("gmpHistory", []), new_points)
                if days_need_refresh(ipo, now_utc):
                    ipo["subsDaysCheckedAt"] = now_utc
                    day_rows = subscription_days(ipo, slug, alphave_page)
                    if day_rows:
                        ipo["subsDays"] = day_rows
                        print(f"{ipo['name']}: day-wise subscription from {len(day_rows)} days")
                print(f"{ipo['name']}: listed, GMP history {len(ipo['gmpHistory'])} points")
                continue

            if new_points:
                latest = new_points[0]  # the table lists newest first
                ipo["gmp"] = latest["gmp"]
                # Use the time Alphave confirmed the current value; fall back to its last change
                confirmed = parse_gmp_asof(alphave_page) or to_utc_iso(latest["t"])
                ipo["gmpUpdated"] = confirmed
                print(f"{ipo['name']}: GMP {ipo['gmp']} from Alphave, confirmed at {confirmed}")
                age_hours = (datetime.fromisoformat(now_utc) - datetime.fromisoformat(confirmed)).total_seconds() / 3600
                if ipo.get("status") in ("live", "upcoming") and age_hours > STALE_AFTER_HOURS:
                    best = fallback_gmp(ipo, slug, confirmed)
                    if best:
                        ipo["gmp"] = round(best[0], 2)
                        ipo["gmpUpdated"] = best[2]
                        print(f"{ipo['name']}: newer GMP {ipo['gmp']} from {best[1]}, confirmed at {best[2]}")
                    else:
                        print(f"{ipo['name']}: Alphave figure is {age_hours:.1f}h old and no newer timestamped figure was found")
            elif ipo.get("status") in ("live", "upcoming"):
                best = fallback_gmp(ipo, slug, "")
                if best:
                    ipo["gmp"] = round(best[0], 2)
                    ipo["gmpUpdated"] = best[2]
                    print(f"{ipo['name']}: GMP {ipo['gmp']} from {best[1]}, confirmed at {best[2]}")
                else:
                    print(f"{ipo['name']}: no GMP found, keeping previous value")
            else:
                print(f"{ipo['name']}: no new GMP history on Alphave, keeping previous value")

            if days_need_refresh(ipo, now_utc):
                ipo["subsDaysCheckedAt"] = now_utc
                day_rows = subscription_days(ipo, slug, alphave_page)
                if day_rows:
                    ipo["subsDays"] = day_rows
                    print(f"{ipo['name']}: day-wise subscription from {len(day_rows)} days")
            if alphave_subs or ipo.get("status") == "live":
                split = fill_hni_split(ipo, alphave_page)
                if alphave_subs:
                    ipo["subs"] = {**(ipo.get("subs") or {}), **alphave_subs, **split}
                    ipo["subsUpdated"] = now
                    print(f"{ipo['name']}: subscription {ipo['subs']}")
                elif split:
                    ipo["subs"] = {**(ipo.get("subs") or {}), **split}
                    ipo["subsUpdated"] = now
                    print(f"{ipo['name']}: subscription split {split}")
            else:
                print(f"{ipo['name']}: no subscription table on Alphave, keeping previous value")

            ipo["gmpHistory"] = merge_history(ipo.get("gmpHistory", []), new_points)
            print(f"{ipo['name']}: GMP history {len(ipo['gmpHistory'])} points")
        except Exception as error:
            print(f"{ipo['name']}: error, kept its previous figures: {error}")

    data["updated"] = now
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
