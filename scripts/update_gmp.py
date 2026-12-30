import html as htmllib
import json
import re
import urllib.request
from collections import Counter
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


def most_common(values):
    # Most frequent value; ties go to the value seen first (higher-priority site)
    counts = Counter(values)
    top = max(counts.values())
    return next(v for v in values if counts[v] == top)


def main():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    now = datetime.now(IST).isoformat(timespec="seconds")
    now_utc = to_utc_iso(now)

    for ipo in data["ipos"]:
        if ipo.get("status") == "listed":
            continue  # GMP and subscription are final once listed
        slug = ipo.get("slug") or slugify(ipo["name"])
        gmp_values = []
        sub_results = []  # one dict per site, in priority order
        for source_name, templates in SOURCES:
            for template in templates:
                page = fetch(template.format(slug=slug))
                if not page:
                    continue
                text = page_text(page)
                if ipo["name"].lower() not in text.lower():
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

        if gmp_values:
            ipo["gmp"] = most_common(gmp_values)
            ipo["gmpUpdated"] = now
            print(f"{ipo['name']}: GMP {ipo['gmp']} from {len(gmp_values)} sites")
        else:
            print(f"{ipo['name']}: no GMP found, keeping previous value")

        if sub_results:
            subs = dict(ipo.get("subs") or {})
            for key in ("total", "qib", "nii", "retail", "ind"):
                vals = [r[key] for r in sub_results if key in r]
                if vals:
                    subs[key] = most_common(vals)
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
        print(f"{ipo['name']}: GMP history {len(ipo['gmpHistory'])} points, {len(new_points)} read from Alphave")

    data["updated"] = now
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
