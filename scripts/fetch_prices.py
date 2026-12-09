#!/usr/bin/env python3
"""Fetch DRAM spot and contract prices and append them to data/history.json.

Primary source is DRAMeXchange (spot table in the homepage HTML, contract
prices from its public JSON endpoint). TrendForce's price page, which carries
the same numbers, is the fallback; it started answering scripts with 403 in
December 2026.

Standard library only, so it runs on GitHub Actions without installing anything.
Run it again on the same day and it overwrites that day's record, which is how
the evening run replaces the morning session's numbers.
"""
import json
import re
import sys
import time
import urllib.request
from html import unescape
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

DX_HOME = "https://www.dramexchange.com/"
DX_CONTRACT = "https://www.dramexchange.com/Home/HomePrice?Source=NationalDramContract"
TF_URL = "https://www.trendforce.com/price/dram/dram_spot"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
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


def get(url, tries=3, **headers):
    """GET with a few retries; raises the last error if every try fails."""
    hdrs = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", **headers}
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", errors="ignore")
        except Exception as e:
            print(f"  {url}: try {n + 1} failed: {e}", file=sys.stderr)
            if n + 1 == tries:
                raise
            time.sleep(10 * (n + 1))


def clean(cell):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", cell)).split())


def dx_spot(html):
    """Spot table from the DRAMeXchange homepage (server-rendered)."""
    m = re.search(r'id="tb_NationalDramSpotPrice">(.*?)</tbody>', html, re.S)
    if not m:
        return {}, None
    prices = {}
    for row in re.findall(r"<tr>(.*?)</tr>", m.group(1), re.S):
        cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7 or cells[0] == "Item":
            continue
        vals = [num(c) for c in cells[1:7]]
        if vals[4] is None:
            continue
        prices[cells[0]] = {"high": vals[0], "low": vals[1], "avg": vals[4], "chg": vals[5]}
    u = re.search(r'id="NationalDramSpotPrice_show_day">.*?Last Update:\s*(\w{3})\.(\d+)\s+(\d{4})\s+(\d{2}:\d{2})',
                  html, re.S)
    updated = None
    if u:
        updated = f"{u.group(3)}-{MONTHS.index(u.group(1)) + 1:02d}-{int(u.group(2)):02d} {u.group(4)}"
    return prices, updated


def dx_contract():
    """DRAM contract prices from DRAMeXchange's JSON endpoint."""
    rows = json.loads(get(DX_CONTRACT, **{"X-Requested-With": "XMLHttpRequest", "Referer": DX_HOME}))
    prices, day, half = {}, None, None
    for it in rows:
        prices[it["show_name"].strip()] = {
            "high": float(it["show_hi"]), "low": float(it["show_lo"]),
            "avg": float(it["show_avg"]), "chg": round(float(it["show_avg_change"]), 2),
        }
        day, half = day or it["show_day"], half or it.get("show_duration")
    if not day:
        return {}, None, None
    d = datetime.fromisoformat(day)
    period = f"{half}H {MONTHS[d.month - 1]}" if half in (1, 2) else MONTHS[d.month - 1]
    return prices, d.strftime("%Y-%m-%d %H:%M"), period


def collect():
    """Returns (prices, meta), trying DRAMeXchange first, then TrendForce."""
    prices, meta = {"spot": {}, "contract": {}}, {}
    try:
        prices["spot"], meta["spot_updated"] = dx_spot(get(DX_HOME))
    except Exception as e:
        print(f"DRAMeXchange spot failed: {e}", file=sys.stderr)
    try:
        prices["contract"], meta["contract_updated"], meta["contract_period"] = dx_contract()
    except Exception as e:
        print(f"DRAMeXchange contract failed: {e}", file=sys.stderr)
    if prices["spot"] and prices["contract"]:
        return prices, meta
    try:
        tp, tm = parse(get(TF_URL, tries=2))
        for k in ("spot", "contract"):
            if not prices[k] and tp[k]:
                prices[k] = tp[k]
                meta[f"{k}_updated"] = tm[f"{k}_updated"]
                if k == "contract":
                    meta["contract_period"] = tm["contract_period"]
    except Exception as e:
        print(f"TrendForce fallback failed: {e}", file=sys.stderr)
    return prices, meta


def main():
    if len(sys.argv) > 1:  # parse a saved TrendForce page instead of fetching (for testing)
        prices, meta = parse(Path(sys.argv[1]).read_text(encoding="utf-8", errors="ignore"))
    else:
        prices, meta = collect()
    if not prices["spot"]:
        sys.exit("No DRAM spot prices found from any source.")

    hist = json.loads(HISTORY.read_text()) if HISTORY.exists() else {"spot": [], "contract": []}
    hist["source"] = DX_HOME

    # Spot: one record per trading day, keyed by the page's own update date.
    spot_date = (meta.get("spot_updated") or datetime.now(TW).strftime("%Y-%m-%d"))[:10]
    rec = {"date": spot_date, "updated": meta.get("spot_updated"), "prices": prices["spot"]}
    hist["spot"] = [r for r in hist["spot"] if r["date"] != spot_date] + [rec]
    hist["spot"].sort(key=lambda r: r["date"])

    # Contract: one record per published period (e.g. "2H Oct").
    if prices["contract"] and meta.get("contract_updated"):
        cdate = meta["contract_updated"][:10]
        crec = {
            "date": cdate, "period": meta.get("contract_period"),
            "updated": meta["contract_updated"], "prices": prices["contract"],
        }
        hist["contract"] = [r for r in hist["contract"] if r["date"] != cdate] + [crec]
        hist["contract"].sort(key=lambda r: r["date"])

    hist["fetched_at"] = datetime.now(TW).strftime("%Y-%m-%d %H:%M (GMT+8)")
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=1) + "\n")
    print(f"spot {spot_date}: {len(prices['spot'])} items; "
          f"contract {meta.get('contract_period')}: {len(prices['contract'])} items")


if __name__ == "__main__":
    main()
