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


def add_expected(data):
    """Add companies that have filed papers but have no dates yet, as 'expected'."""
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
        if ipo.get("status") == "listed" and ipo.get("allotment") and ipo.get("listing"):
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

    sector_map = build_sector_map()
    for ipo in data["ipos"]:
        if not ipo.get("sector") and norm_name(ipo["name"]) in sector_map:
            ipo["sector"] = sector_map[norm_name(ipo["name"])]

    add_new_ipos(data, today_iso)
    add_expected(data)
    fill_descriptions(data)
    fill_sectors(data)
    refresh_dates(data)
    fill_missing_bid_dates(data)
    update_statuses(data, today_iso)

    for ipo in data["ipos"]:
        if ipo.get("status") == "expected":
            continue  # expected issues have no figures yet
        is_listed = ipo.get("status") == "listed"
        if is_listed and ipo.get("gmpHistory"):
            continue  # listed figures are final and their history is already recorded
        slug = ipo.get("slug") or slugify(ipo["name"])

        # Primary source: Alphave, with timestamped GMP and day-wise subscription tables
        alphave_page = fetch(ALPHAVE_GMP_PAGE.format(slug=slug))
        new_points = parse_history(alphave_page) if alphave_page else []
        alphave_subs = parse_subscription(alphave_page) if alphave_page else None

        if is_listed:
            # Listed: keep the final GMP and subscription as they are, but record the history once
            ipo["gmpHistory"] = merge_history(ipo.get("gmpHistory", []), new_points)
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

    data["updated"] = now
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
