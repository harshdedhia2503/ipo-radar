import html as htmllib
import json
import re
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data.json"
IST = timezone(timedelta(hours=5, minutes=30))

# Sites in priority order. {slug} is the IPO name in lowercase with hyphens.
SOURCES = [
    ("gmpwala.in", ["https://gmpwala.in/ipo/{slug}"]),
    ("alphave.in", ["https://www.alphave.in/ipo/{slug}/gmp"]),
    ("ipomaster.net", ["https://ipomaster.net/ipo/{slug}-ipo/gmp", "https://ipomaster.net/ipo/{slug}/gmp"]),
    ("ipo4u.in", ["https://www.ipo4u.in/ipo-grey-market/{slug}-gmp"]),
    ("gmptoday.in", ["https://gmptoday.in/ipo/{slug}/"]),
    ("ipowiz.in", ["https://www.ipowiz.in/ipo/gmp/{slug}-ipo", "https://www.ipowiz.in/ipo/gmp/{slug}"]),
    ("ipogyani.com", ["https://ipogyani.com/ipo/{slug}-ipo/gmp", "https://ipogyani.com/ipo/{slug}/gmp"]),
    ("gmponipo.com", ["https://gmponipo.com/ipo/{slug}-limited", "https://gmponipo.com/ipo/{slug}"]),
    ("theipolist.in", ["https://theipolist.in/ipo-details/{slug}"]),
]

# Alphave keeps a full, timestamped GMP history for every issue
ALPHAVE_GMP_PAGE = "https://www.alphave.in/ipo/{slug}/gmp"
ALPHAVE_DETAIL_PAGE = "https://www.alphave.in/ipo/{slug}"
# Alphave's lists of open and upcoming issues, used to find new IPOs automatically
ALPHAVE_LIST_PAGES = ["https://www.alphave.in/ipo?tab=open", "https://www.alphave.in/ipo?tab=upcoming"]
MAX_NEW_PER_RUN = 25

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
HISTORY_ROW_RE = re.compile(
    r'<time dateTime="([^"]+)".*?</time></td><td class="r">₹(?:<!-- -->)?(-?[\d.]+)</td>', re.S
)


def slugify(name):
    s = name.lower().replace("limited", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def fetch(url):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status != 200:
                return None
            return r.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"  fetch failed {url}: {e}")
        return None


def page_text(page):
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", page))
    return re.sub(r"\s+", " ", text)


def is_same_ipo(name, page, text):
    """The IPO's name must appear at the start of the page, not only in a list of other IPOs further down."""
    return name.lower() in text[:1500].lower()


def extract_gmp(page, text):
    m = re.search(r'"name":"Latest Grey Market Premium \(GMP\)","value":(-?\d+(?:\.\d+)?)', page)
    if m:
        return float(m.group(1))
    m = re.search(r"GMP[^.]{0,40}?(?:₹|Rs\.?|INR)\s*(-?\d+(?:\.\d+)?)", text, re.I)
    return float(m.group(1)) if m else None


def extract_subs(text):
    out = {}
    for key, rx in (("total", SUB_TOTAL_RE), ("qib", QIB_RE), ("nii", NII_RE), ("retail", RETAIL_RE), ("ind", IND_RE)):
        m = rx.search(text)
        if m and 0 < float(m.group(1)) < 2000:
            out[key] = float(m.group(1))
    return out


def parse_history(page):
    """Read Alphave's GMP history table: every change with its exact time."""
    i = page.find('class="id-gmph-t"')
    if i < 0:
        return []
    end = page.find("</table>", i)
    segment = page[i:end] if end > i else page[i:]
    return [{"t": t, "gmp": float(g)} for t, g in HISTORY_ROW_RE.findall(segment)]


def to_utc_iso(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="seconds")


def merge_history(existing, new_points, now_iso, current_gmp):
    """Combine stored history with new points, keep one entry per time, add the current reading if it changed."""
    by_time = {}
    for p in list(existing) + list(new_points):
        by_time.setdefault(to_utc_iso(p["t"]), p["gmp"])
    hist = [{"t": t, "gmp": g} for t, g in sorted(by_time.items())]
    if current_gmp is not None and (not hist or hist[-1]["gmp"] != current_gmp):
        hist.append({"t": now_iso, "gmp": current_gmp})
    return hist


def iso_from(text, default_year=None):
    """'28 Dec 2026' -> '2026-12-28'. A date with no year uses default_year."""
    text = text.strip()
    if not re.search(r"\d{4}$", text) and default_year:
        text = f"{text} {default_year}"
    try:
        return datetime.strptime(text, "%d %b %Y").date().isoformat()
    except ValueError:
        return None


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
    listing = re.search(r"Listing date[^0-9]{0,40}(\d{1,2} \w{3}(?: \d{4})?)", text)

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
    }


def status_for(today_iso, bid_open, bid_close, listing):
    if listing and today_iso >= listing:
        return "listed"
    if bid_close and today_iso > bid_close:
        return "closed"
    if bid_open and today_iso >= bid_open:
        return "live"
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
            "subs": {},
            "gmp": None,
            "gmpUpdated": None,
            "gmpHistory": [],
        }
        data["ipos"].append(entry)
        known.add(slug)
        added += 1
        print(f"NEW IPO added: {entry['name']} ({entry['segment']}, {st})")
    return added


def fill_missing_dates(data):
    """For IPOs added without dates, read them from their Alphave page once they appear."""
    for ipo in data["ipos"]:
        if ipo.get("status") == "listed" or ipo.get("bidOpen"):
            continue
        slug = ipo.get("slug") or slugify(ipo["name"])
        page = fetch(ALPHAVE_DETAIL_PAGE.format(slug=slug))
        info = parse_detail_page(page, slug) if page else None
        if info and info["bidOpen"]:
            ipo["bidOpen"] = info["bidOpen"]
            ipo["bidClose"] = info["bidClose"]
            ipo["listing"] = info["listing"] or ipo.get("listing")
            print(f"{ipo['name']}: dates filled in ({info['bidOpen']} to {info['bidClose']})")


def update_statuses(data, today_iso):
    for ipo in data["ipos"]:
        if ipo.get("status") == "listed" and ipo.get("listing"):
            continue
        if not ipo.get("bidOpen") and not ipo.get("bidClose"):
            continue
        new_status = status_for(today_iso, ipo.get("bidOpen"), ipo.get("bidClose"), ipo.get("listing"))
        if new_status != ipo.get("status"):
            print(f"{ipo['name']}: status {ipo.get('status')} -> {new_status}")
            ipo["status"] = new_status


def main():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    now = datetime.now(IST).isoformat(timespec="seconds")
    now_utc = to_utc_iso(now)
    today_iso = datetime.now(IST).date().isoformat()

    add_new_ipos(data, today_iso)
    fill_missing_dates(data)
    update_statuses(data, today_iso)

    for ipo in data["ipos"]:
        if ipo.get("status") == "listed":
            continue  # GMP and subscription are final once listed
        slug = ipo.get("slug") or slugify(ipo["name"])
        gmp_values = []  # in source-priority order
        sub_results = []  # one dict per site, in priority order
        for source_name, templates in SOURCES:
            for template in templates:
                page = fetch(template.format(slug=slug))
                if not page:
                    continue
                text = page_text(page)
                if not is_same_ipo(ipo["name"], page, text):
                    print(f"{ipo['name']}: {source_name} page is for a different IPO, skipped")
                    continue
                gmp = extract_gmp(page, text)
                subs = extract_subs(text)
                if gmp is not None:
                    gmp_values.append(round(gmp, 2))
                if subs:
                    sub_results.append(subs)
                if gmp is not None or subs:
                    print(f"{ipo['name']}: {source_name} -> gmp={gmp} subs={subs}")
                    break  # one working page per site is enough

        # Use the highest-priority source that has a figure (the most recent source)
        if gmp_values:
            ipo["gmp"] = gmp_values[0]
            ipo["gmpUpdated"] = now
            print(f"{ipo['name']}: GMP {ipo['gmp']}")
        else:
            print(f"{ipo['name']}: no GMP found, keeping previous value")

        if sub_results:
            subs = dict(ipo.get("subs") or {})
            for key in ("total", "qib", "nii", "retail", "ind"):
                vals = [r[key] for r in sub_results if key in r]
                if vals:
                    subs[key] = vals[0]
            ipo["subs"] = subs
            ipo["subsUpdated"] = now
            print(f"{ipo['name']}: subscription {subs}")
        else:
            print(f"{ipo['name']}: no subscription found, keeping previous value")

        # GMP history: Alphave's timestamped table, plus this run's reading
        alphave_page = fetch(ALPHAVE_GMP_PAGE.format(slug=slug))
        new_points = parse_history(alphave_page) if alphave_page else []
        ipo["gmpHistory"] = merge_history(
            ipo.get("gmpHistory", []),
            new_points,
            now_utc,
            ipo.get("gmp") if gmp_values else None,
        )
        print(f"{ipo['name']}: GMP history {len(ipo['gmpHistory'])} points")

    data["updated"] = now
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
