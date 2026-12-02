#!/usr/bin/env python3
"""Fetch public indicators from the FRED API plus public article headlines; write site/data.json.

Rules this script follows
- The FRED API key is read from the FRED_API_KEY environment variable. Never hardcode it.
- A series that fails to download does not wipe the dashboard. Its previous data is carried
  forward and flagged, the script still writes data.json, and it exits with code 3 so the
  workflow run shows red.
- "last_full_refresh_utc" only moves forward when EVERY series downloaded successfully.
  "generated_at_utc" is simply the time of the latest attempt. Each series' "latest_date"
  is the newest observation the source has published (a third, separate idea).
- Articles are secondary. A failed article source is logged and skipped, never fatal.
  Only headline, date and link are stored.
"""
import datetime as dt
import email.utils
import html.parser
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(ROOT, "site", "data.json")
SAMPLE_START = "2019-01-01"
YOY_FETCH_START = "2017-12-01"  # extra history so year-over-year starts exactly at SAMPLE_START
FRED_BASE = "https://api.stlouisfed.org/fred"
USER_AGENT = os.environ.get(
    "NEWS_USER_AGENT",
    "CreditMonitor/1.0 (personal research dashboard; once-daily headline fetch)",
)

# ---------------------------------------------------------------------------
# Series. Confirm each ID on its FRED page; the dashboard also shows FRED's own title for each.
# ---------------------------------------------------------------------------
def S(id, short, units, frequency, source, original, decimals, kind, transformation="None. Levels as published.", yoy=False):
    return {
        "id": id, "short": short, "units": units, "frequency": frequency, "source": source,
        "original_source_url": original, "decimals": decimals, "kind": kind,
        "transformation": transformation, "yoy": yoy,
    }

FED = "Board of Governors of the Federal Reserve System, via FRED"
SERIES = [
    S("DFEDTARU", "Fed funds target (upper)", "Percent", "Daily", FED, "https://www.federalreserve.gov/monetarypolicy/openmarket.htm", 2, "daily"),
    S("SOFR", "SOFR", "Percent, annualized", "Daily", "Federal Reserve Bank of New York, via FRED", "https://www.newyorkfed.org/markets/reference-rates/sofr", 2, "daily"),
    S("DGS2", "2-year Treasury", "Percent", "Daily", "U.S. Treasury / Federal Reserve H.15, via FRED", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve", 2, "daily"),
    S("DGS10", "10-year Treasury", "Percent", "Daily", "U.S. Treasury / Federal Reserve H.15, via FRED", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve", 2, "daily"),
    S("T10Y2Y", "10-year minus 2-year", "Percentage points", "Daily", "Federal Reserve Bank of St. Louis (calculated from Treasury yields), via FRED", "https://fred.stlouisfed.org/series/T10Y2Y", 2, "daily"),
    S("BAMLH0A0HYM2", "High yield", "Percent over Treasuries", "Daily", "ICE Data Indices, via FRED", "https://fred.stlouisfed.org/series/BAMLH0A0HYM2", 2, "daily", "None. Option-adjusted spread, levels as published."),
    S("BAMLC0A4CBBB", "BBB", "Percent over Treasuries", "Daily", "ICE Data Indices, via FRED", "https://fred.stlouisfed.org/series/BAMLC0A4CBBB", 2, "daily", "None. Option-adjusted spread, levels as published."),
    S("BAMLH0A3HYC", "CCC and lower", "Percent over Treasuries", "Daily", "ICE Data Indices, via FRED", "https://fred.stlouisfed.org/series/BAMLH0A3HYC", 2, "daily", "None. Option-adjusted spread, levels as published."),
    S("DRTSCILM", "Banks tightening standards", "Net percent of banks", "Quarterly", "Federal Reserve Senior Loan Officer Survey, via FRED", "https://www.federalreserve.gov/data/sloos.htm", 1, "quarterly", "None. Net percentage as published."),
    S("DRSDCILM", "Banks reporting stronger demand", "Net percent of banks", "Quarterly", "Federal Reserve Senior Loan Officer Survey, via FRED", "https://www.federalreserve.gov/data/sloos.htm", 1, "quarterly", "None. Net percentage as published."),
    S("DRBLACBS", "Delinquency rate", "Percent of loans, seasonally adjusted", "Quarterly", FED, "https://www.federalreserve.gov/releases/chargeoff/", 2, "quarterly"),
    S("CORBLACBS", "Charge-off rate", "Percent of loans, seasonally adjusted annual rate", "Quarterly", FED, "https://www.federalreserve.gov/releases/chargeoff/", 2, "quarterly"),
    S("NFCI", "NFCI", "Index, 0 = average conditions", "Weekly", "Federal Reserve Bank of Chicago, via FRED", "https://www.chicagofed.org/research/data/nfci/current-data", 2, "weekly", "None. Index as published."),
    S("CPIAUCSL", "Headline CPI", "Percent change from a year earlier", "Monthly", "U.S. Bureau of Labor Statistics, via FRED", "https://www.bls.gov/cpi/", 1, "monthly",
      "Year-over-year percent change, calculated here from the published index level.", yoy=True),
    S("CPILFESL", "Core CPI", "Percent change from a year earlier", "Monthly", "U.S. Bureau of Labor Statistics, via FRED", "https://www.bls.gov/cpi/", 1, "monthly",
      "Year-over-year percent change, calculated here from the published index level.", yoy=True),
    S("T5YIE", "5-year breakeven", "Percent", "Daily", "Federal Reserve Bank of St. Louis (calculated from Treasury data), via FRED", "https://fred.stlouisfed.org/series/T5YIE", 2, "daily"),
    S("T10YIE", "10-year breakeven", "Percent", "Daily", "Federal Reserve Bank of St. Louis (calculated from Treasury data), via FRED", "https://fred.stlouisfed.org/series/T10YIE", 2, "daily"),
    S("DCOILBRENTEU", "Brent crude", "U.S. dollars per barrel", "Daily", "U.S. Energy Information Administration, via FRED", "https://www.eia.gov/dnav/pet/hist/RBRTED.htm", 2, "daily"),
    S("NASDAQCOM", "Nasdaq Composite", "Index level", "Daily", "NASDAQ OMX Group, via FRED", "https://fred.stlouisfed.org/series/NASDAQCOM", 0, "daily"),
    S("SP500", "S&P 500", "Index level", "Daily", "S&P Dow Jones Indices LLC, via FRED", "https://fred.stlouisfed.org/series/SP500", 0, "daily"),
    S("VIXCLS", "VIX", "Index level", "Daily", "Chicago Board Options Exchange, via FRED", "https://fred.stlouisfed.org/series/VIXCLS", 2, "daily"),
]

# Each chart can combine series that share units. Sections group charts on the page.
SECTIONS = [
    {"key": "rates", "title": "Rates and funding"},
    {"key": "credit", "title": "Credit stress and lending conditions"},
    {"key": "inflation", "title": "Inflation and oil"},
    {"key": "ai", "title": "AI and equities"},
]
CHARTS = [
    {"key": "policy", "section": "rates", "title": "Policy rate and overnight funding",
     "why": "Most direct-lending loans float off SOFR, so these two set the base cost of borrowing.", "series": ["DFEDTARU", "SOFR"]},
    {"key": "ust", "section": "rates", "title": "Treasury yields",
     "why": "Where borrowing costs are heading across the curve.", "series": ["DGS2", "DGS10"]},
    {"key": "slope", "section": "rates", "title": "Yield curve slope",
     "why": "Ten-year minus two-year. Below zero means the curve is inverted.", "series": ["T10Y2Y"]},
    {"key": "spreads", "section": "credit", "title": "High-yield and BBB spreads",
     "why": "Public-market credit stress, the closest liquid read on private lending conditions.", "series": ["BAMLH0A0HYM2", "BAMLC0A4CBBB"]},
    {"key": "ccc", "section": "credit", "title": "Weakest credits: CCC and lower spread",
     "why": "The weakest borrowers tend to show stress before the broad index does.", "series": ["BAMLH0A3HYC"]},
    {"key": "sloos", "section": "credit", "title": "Bank lending standards and loan demand",
     "why": "When banks tighten, borrowers look to private lenders. Positive tightening means net tightening.", "series": ["DRTSCILM", "DRSDCILM"]},
    {"key": "loans", "section": "credit", "title": "Business loan performance",
     "why": "Hard data on how commercial and industrial loans are actually performing.", "series": ["DRBLACBS", "CORBLACBS"]},
    {"key": "nfci", "section": "credit", "title": "Financial conditions",
     "why": "Positive means tighter than average conditions; negative means looser.", "series": ["NFCI"]},
    {"key": "cpi", "section": "inflation", "title": "CPI inflation, year over year",
     "why": "The gap between headline and core shows how much inflation is energy-driven.", "series": ["CPIAUCSL", "CPILFESL"]},
    {"key": "breakeven", "section": "inflation", "title": "Market-implied inflation",
     "why": "What bond markets expect, separate from the latest inflation print.", "series": ["T5YIE", "T10YIE"]},
    {"key": "brent", "section": "inflation", "title": "Brent crude oil",
     "why": "A main driver of headline inflation and of rate expectations.", "series": ["DCOILBRENTEU"]},
    {"key": "nasdaq", "section": "ai", "title": "Nasdaq Composite",
     "why": "A rough read on the technology and AI-driven part of the equity market.", "series": ["NASDAQCOM"]},
    {"key": "sp500", "section": "ai", "title": "S&P 500",
     "why": "The broad equity market, for comparison with the Nasdaq.", "series": ["SP500"]},
    {"key": "vix", "section": "ai", "title": "VIX volatility index",
     "why": "Equity-market fear gauge. Spikes mark sharp swings in stocks.", "series": ["VIXCLS"]},
]

# ---------------------------------------------------------------------------
# Articles (headline, date and link only)
# ---------------------------------------------------------------------------
MUFG_URL = "https://www.mufgamericas.com/insights-and-experience/capital-markets-strategy"
RSS_FEEDS = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss"),
]
AI_PATTERN = re.compile(
    r"\bAI\b|\bA\.I\.|nvidia|\bgpus?\b|\bchips?\b|semiconductor|\bsemi\b|data cent|hyperscal|big tech|robot|machine learning|\bLLM\b",
    re.I,
)
ITEMS_PER_SECTION = 14


def http_get(url, retries=3, timeout=30):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET failed for {url.split('?')[0]}: {last}")


def fred(endpoint, api_key, **params):
    params.update({"api_key": api_key, "file_type": "json"})
    url = f"{FRED_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    return json.loads(http_get(url))


def yoy_points(points):
    """Year-over-year percent change from monthly (date, level) points."""
    by_month = {(int(d[:4]), int(d[5:7])): v for d, v in points}
    out = []
    for d, v in points:
        y, m = int(d[:4]), int(d[5:7])
        prev = by_month.get((y - 1, m))
        if prev:
            out.append([d, round((v / prev - 1) * 100, 3)])
    return out


def fetch_series(cfg, api_key):
    meta = fred("series", api_key, series_id=cfg["id"])["seriess"][0]
    start = YOY_FETCH_START if cfg["yoy"] else SAMPLE_START
    obs = fred("series/observations", api_key, series_id=cfg["id"], observation_start=start)["observations"]
    points = [[o["date"], float(o["value"])] for o in obs if o["value"] not in (".", "")]
    if cfg["yoy"]:
        points = [p for p in yoy_points(points) if p[0] >= SAMPLE_START]
    if not points:
        raise RuntimeError("no observations returned")
    out = dict(cfg)
    out.update({
        "fred_title": meta.get("title"),
        "fred_last_updated": meta.get("last_updated"),
        "latest_date": points[-1][0],
        "latest_value": points[-1][1],
        "observations": points,
        "status": "ok",
        "error": None,
    })
    return out


# ----- MUFG listing parser: finds table rows with a date cell and a link -----
class RowParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._cells, self._cell, self._href, self._in_tr, self._in_td = [], [], [], None, False, False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._in_tr, self._cells, self._href = True, [], None
        elif tag in ("td", "th") and self._in_tr:
            self._in_td, self._cell = True, []
        elif tag == "a" and self._in_tr and self._href is None:
            self._href = dict(attrs).get("href")

    def handle_data(self, data):
        if self._in_td:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._in_td:
            self._cells.append(" ".join("".join(self._cell).split()))
            self._in_td = False
        elif tag == "tr" and self._in_tr:
            if self._cells and self._href:
                self.rows.append((self._cells, self._href))
            self._in_tr = False


DATE_RE = re.compile(r"(\d{1,2})\D+(\d{1,2})\D+(\d{4})")


def fetch_mufg():
    parser = RowParser()
    parser.feed(http_get(MUFG_URL, retries=2).decode("utf-8", "replace"))
    items = []
    for cells, href in parser.rows:
        m = DATE_RE.search(cells[0])
        if not m or len(cells) < 2:
            continue
        mm, dd, yy = (int(x) for x in m.groups())
        try:
            published = dt.date(yy, mm, dd).isoformat()
        except ValueError:
            continue
        title = cells[1].strip()
        if title:
            items.append({
                "source": "MUFG Capital Markets Strategy", "title": title,
                "link": urllib.parse.urljoin(MUFG_URL, href), "published": published,
                "force_ai": bool(re.search(r"AI_(Chart_)?Weekly", href)),
            })
    if not items:
        raise RuntimeError("no rows found (page layout may have changed)")
    return items


def fetch_rss(label, url):
    root = ET.fromstring(http_get(url, retries=2))
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        try:
            published = email.utils.parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(dt.timezone.utc).date().isoformat()
        except (TypeError, ValueError):
            published = ""
        if title and link:
            items.append({"source": label, "title": title, "link": link, "published": published, "force_ai": False})
        if len(items) >= 10:
            break
    return items


def build_news():
    pool, errors = [], []
    sources = [("MUFG Capital Markets Strategy", fetch_mufg)] + [(l, (lambda l=l, u=u: fetch_rss(l, u))) for l, u in RSS_FEEDS]
    for label, fn in sources:
        try:
            got = fn()
            pool.extend(got)
            print(f"news OK   {label}: {len(got)} items")
        except Exception as exc:  # noqa: BLE001 - articles are best-effort
            errors.append(f"{label}: {exc}")
            print(f"news FAIL {label}: {exc}")
    seen, ai, general = set(), [], []
    for it in sorted(pool, key=lambda i: i["published"], reverse=True):
        if it["link"] in seen:
            continue
        seen.add(it["link"])
        is_ai = it.pop("force_ai") or bool(AI_PATTERN.search(it["title"]))
        (ai if is_ai else general).append(it)
    return {"ai": ai[:ITEMS_PER_SECTION], "general": general[:ITEMS_PER_SECTION], "errors": errors}


def load_previous():
    try:
        with open(OUT_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def write_step_summary(series, now_iso, failures):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["## Refresh summary", f"Attempt time (UTC): `{now_iso}`", ""]
    if failures:
        lines += ["**Some series failed and were carried forward:**"] + [f"- {f}" for f in failures] + [""]
    lines += ["| Series | Status | Observations | Latest observation | Latest value |", "|---|---|---|---|---|"]
    for s in series:
        lines.append(f"| {s['id']} | {s['status']} | {len(s['observations'])} | {s['latest_date']} | {s['latest_value']} |")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main():
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if not api_key:
        sys.exit("FRED_API_KEY is not set. Add it as a repository secret (or export it locally).")

    prev = load_previous()
    prev_series = {s["id"]: s for s in prev.get("series", [])}
    results, failures = [], []
    for cfg in SERIES:
        try:
            s = fetch_series(cfg, api_key)
            print(f"FRED OK   {s['id']}: {len(s['observations'])} obs, latest {s['latest_date']} = {s['latest_value']}  ({s['fred_title']})")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{cfg['id']}: {exc}")
            print(f"FRED FAIL {cfg['id']}: {exc}")
            old = prev_series.get(cfg["id"])
            if not old:
                continue  # never fetched: leave it out; the page notes the gap
            s = dict(old)
            s.update({"status": "carried_forward", "error": str(exc)})
        results.append(s)

    if not results:
        sys.exit("No series could be fetched; data.json left unchanged.\n" + "\n".join(failures))

    now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    payload = {
        "generated_at_utc": now_iso,
        "last_full_refresh_utc": now_iso if not failures else prev.get("last_full_refresh_utc"),
        "sample_start": SAMPLE_START,
        "sections": SECTIONS,
        "charts": CHARTS,
        "series": results,
        "news": build_news(),
        "failures": failures,
    }

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    tmp = OUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, separators=(",", ":"))
    os.replace(tmp, OUT_PATH)  # atomic: a half-written file never replaces good data
    write_step_summary(results, now_iso, failures)
    print(f"Wrote {OUT_PATH} at {now_iso}")
    if failures:
        sys.exit(3)  # data was written, but make the workflow run show red


if __name__ == "__main__":
    main()
