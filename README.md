# U.S. Credit and Markets Monitor

A self-updating dashboard that tracks the rates, inflation, credit, and equity conditions that matter for private credit and the AI-driven market cycle. It pulls public data on a schedule, redraws its charts, and shows when it last refreshed separately from the date of each source's latest observation.

## What it shows

- **Rates and funding:** Fed funds target, SOFR, Treasury yields, yield curve slope
- **Credit stress and lending conditions:** high-yield, BBB and CCC spreads; bank lending standards and loan demand; business loan delinquency and charge-off rates; financial conditions index
- **Inflation and oil:** headline and core CPI (year over year), breakeven inflation, Brent crude
- **AI and equities:** Nasdaq Composite, S&P 500, VIX
- **Articles:** two lists of headlines, one on AI, chips and technology financing, one on markets and macro
- **Cited figures:** an optional table of published statistics that have no free data feed (hidden until you add entries)

## Data and sources

Charts use series from FRED, the St. Louis Fed's data service, which republishes data from the Federal Reserve, Treasury, the Bureau of Labor Statistics, the Energy Information Administration, the Chicago Fed, ICE and others. Every chart lists its units, frequency, source and latest observation date, shows FRED's own title for each series, and links to the original publisher. Series are shown as published, except the two CPI lines, which are year-over-year percent changes calculated from the index.

Articles show headline, date and link only, credited to the publisher. They come from MUFG's public Capital Markets Strategy listing and Federal Reserve and SEC feeds. Review each publisher's terms of use before relying on this in anything beyond personal use.

Cited figures are single statistics taken from public reports, with the publisher, an as-of date and a link. Charts and tables are not reproduced. They are updated by hand in `site/cited_figures.json` and flagged when older than about four months.

## Setup

1. Create a **new** FRED API key at fred.stlouisfed.org (My Account, API Keys). Do not reuse an old one.
2. Create a GitHub repository and add these files, keeping the folder structure:
   - `fetch_data.py`
   - `README.md`
   - `site/index.html`
   - `site/cited_figures.json`
   - `.github/workflows/refresh.yml`
3. In the repo, go to Settings, Secrets and variables, Actions, and add a secret named `FRED_API_KEY`. Never put the key in a file.
4. In Settings, Pages, set the source to GitHub Actions.
5. Run the workflow once from the Actions tab ("Refresh data and deploy", Run workflow).

## How refresh works

A scheduled workflow runs hourly on weekdays (about 8am to 6pm Central) plus once overnight. It fetches the data and redeploys the page every time, so the "Last successful refresh" time stays current. It only saves a new copy of `site/data.json` to the repository when the data values or headlines actually changed, which keeps the history readable. You can also start a run any time from the Actions tab.

If one series fails to download, its previous data is kept and flagged, the rest still update, and the run is marked failed so you notice. The "Last successful refresh" time only moves forward when every series downloaded. If the article page layout changes, the article lists may come back empty; the rest of the dashboard is unaffected. Most series only change once a day, week, month or quarter, so many runs will find nothing new.

## Before you rely on it

- The first run prints FRED's title for every series. Check each one against what the chart says it is.
- Quarterly and monthly series are dated at the start of their period, so they look older than they are.
- ICE credit spread history on FRED is limited to roughly three years.
- Scheduled runs can start a few minutes late and pause after 60 days without repository activity.
- Private credit has no public index. This tracks the conditions around it, not private credit returns.
- For information only. Not investment advice.
