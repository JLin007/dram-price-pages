#!/usr/bin/env python3
"""Fetch DRAM spot and contract prices from TrendForce's public price page
and append them to data/history.json.

Standard library only, so it runs on GitHub Actions without installing anything.
Run it again on the same day and it overwrites that day's record, which is how
the evening run replaces the morning session's numbers.
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

URL = "https://www.trendforce.com/price/dram/dram_spot"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "data" / "history.json"
TW = timezone(timedelta(hours=8))

# Sections we keep, keyed by how the page titles them.
SECTIONS = {
    "DRAM Spot Price": "spot",
    "DRAM Contract Price": "contract",
}


class PriceParser(HTMLParser):
    """Collects every table row as a list of cell texts, tagged with the most
    recent section title and 'Last Update' line seen before it."""

    def __init__(self):
        super().__init__()
        self.rows = []  # (section_title, last_update, [cells])
        self.section = None
        self.last_update = None
        self._title_depth = 0
        self._title_buf = []
        self._in_cell = False
        self._cell = []
        self._row = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if tag == "div" and "price-title" in cls.split():
            self._title_depth = 1
            self._title_buf = []
        elif self._title_depth and tag == "div":
            self._title_depth += 1
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._in_cell = True
            self._cell = []

    def handle_endtag(self, tag):
        if self._title_depth and tag == "div":
            self._title_depth -= 1
            if self._title_depth == 0:
                self.section = " ".join("".join(self._title_buf).split())
                self.last_update = None
        if tag in ("td", "th") and self._in_cell:
            self._in_cell = False
            self._row.append(" ".join("".join(self._cell).split()))
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.rows.append((self.section, self.last_update, self._row))
            self._row = None

    def handle_data(self, data):
        if self._title_depth:
            self._title_buf.append(data)
        if self._in_cell:
            self._cell.append(data)
        m = re.search(r"Last Update\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", data)
        if m:
            self.last_update = m.group(1)


def num(s):
    s = s.replace(",", "").replace("%", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def parse(html):
    p = PriceParser()
    p.feed(html)
    out = {"spot": {}, "contract": {}}
    meta = {}
    for title, updated, cells in p.rows:
        if not title or not cells or cells[0] == "Item":
            continue
        key = next((v for k, v in SECTIONS.items() if title.startswith(k)), None)
        if not key:
            continue
        name = cells[0].strip()
        vals = [num(c) for c in cells[1:]]
        if key == "spot" and len(vals) >= 6 and vals[4] is not None:
            out["spot"][name] = {
                "high": vals[0], "low": vals[1], "avg": vals[4], "chg": vals[5],
            }
        elif key == "contract" and len(vals) >= 5 and vals[2] is not None:
            out["contract"][name] = {
                "high": vals[0], "low": vals[1], "avg": vals[2], "chg": vals[3],
            }
        else:
            continue
        meta[key] = {"updated": updated, "title": title}
    period = re.search(r"\(([^)]+)\)", meta.get("contract", {}).get("title", ""))
    return out, {
        "spot_updated": meta.get("spot", {}).get("updated"),
        "contract_updated": meta.get("contract", {}).get("updated"),
        "contract_period": period.group(1) if period else None,
    }


def main():
    if len(sys.argv) > 1:  # parse a saved page instead of fetching (for testing)
        html = Path(sys.argv[1]).read_text(encoding="utf-8", errors="ignore")
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            html = r.read().decode("utf-8", errors="ignore")

    prices, meta = parse(html)
    if not prices["spot"]:
        sys.exit("No DRAM spot prices found; the page layout may have changed.")

    hist = json.loads(HISTORY.read_text()) if HISTORY.exists() else {
        "source": URL, "spot": [], "contract": [],
    }

    # Spot: one record per trading day, keyed by the page's own update date.
    spot_date = (meta["spot_updated"] or datetime.now(TW).strftime("%Y-%m-%d"))[:10]
    rec = {"date": spot_date, "updated": meta["spot_updated"], "prices": prices["spot"]}
    hist["spot"] = [r for r in hist["spot"] if r["date"] != spot_date] + [rec]
    hist["spot"].sort(key=lambda r: r["date"])

    # Contract: one record per published period (e.g. "2H Oct").
    if prices["contract"] and meta["contract_updated"]:
        cdate = meta["contract_updated"][:10]
        crec = {
            "date": cdate, "period": meta["contract_period"],
            "updated": meta["contract_updated"], "prices": prices["contract"],
        }
        hist["contract"] = [r for r in hist["contract"] if r["date"] != cdate] + [crec]
        hist["contract"].sort(key=lambda r: r["date"])

    hist["fetched_at"] = datetime.now(TW).strftime("%Y-%m-%d %H:%M (GMT+8)")
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=1) + "\n")
    print(f"spot {spot_date}: {len(prices['spot'])} items; "
          f"contract {meta['contract_period']}: {len(prices['contract'])} items")


if __name__ == "__main__":
    main()
