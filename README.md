# US Market Sector Explorer

**Live:** https://superchessmachine.github.io/us-market-sector-explorer/

See how the S&P 500, S&P 400, S&P 600, S&P 1500, Nasdaq-100 and Dow would have moved since January 2000 if you removed or isolated any of 160+ GICS sub-industries, sectors, or individual companies.

![screenshot](screenshot.png)

## What you can do

- **Tick industries on or off.** Check boxes cover every sector and sub-industry. Hover an industry to see what it contains, its trend and its leaders.
- **Keep only the leaders.** For example, top 3 by free cash flow in each industry as of January 2010, ranked without hindsight. You can rank by market cap, revenue, revenue growth, return, net income, FCF, FCF yield, FCF margin, P/E or P/S.
- **Build baskets.** Type tickers, or save your current selection. Each basket gets its own line, up to three.
- **Leave out tickers.** There's a one-click Magnificent 7 option.
- **Weight three ways.** Market cap, equal, or price (Dow-style).
- **Measure any stretch.** Drag across the chart to see the change between two dates.
- **Hover anything.** Stocks show their price history. Revenue, net income and FCF figures show their yearly history since 2009.

Everything runs in the browser from one `index.html` and one `data.json`. There are no libraries, no build step and no tracking. Your settings are saved in localStorage.

## Caveats (read these)

- **Survivor bias.** Rebuilt from *today's* members, an index flatters the past. The S&P 500 rebuilt that way is up about 570% since 2000, against about 400% for the real one. For the S&P 500 you can instead pick the **actual members at each date**, or **one year's members** followed forward, including those that later left. That brings the rebuilt S&P 500 to about +411% against the real +406%. Companies that were bought out or went bankrupt still have no free price data, about half of the 2000 members and a tenth of the 2020 ones. The page lists them, and matches a past member to a price history only when the company name agrees, because tickers get reused. Other indexes use today's members only.
- **Look-ahead bias.** "Top X by Y" can rank as of today, which uses hindsight. It can also rank as of the chart's start or any January since 2000, using only what was known then: that week's price, the prior year's SEC accounts, and that year's share count from SEC cover pages. Accounts start in 2009 and share counts in 2010, so earlier dates borrow the first available year, and the page says so.
- **Fixed share counts.** Share counts are held at today's level, so cap weights ignore past buybacks and issuance. Past P/E is not shown for the same reason.
- **Price only.** Prices are split-adjusted but exclude dividends.
- **FCF definition.** Free cash flow is operating cash flow minus capital expenditure, as reported in SEC XBRL. It means little for banks and insurers.

## Data sources

| Data | Source | Terms |
|---|---|---|
| Index members, GICS labels | Wikipedia lists of S&P 500/400/600 and Nasdaq-100 companies | CC BY-SA 4.0 |
| S&P 500 membership since 1996 | [fja05680/sp500](https://github.com/fja05680/sp500) | MIT |
| Past members' names, industries, exit reasons | Yearly snapshots of Wikipedia's S&P 500 list and its change log | CC BY-SA 4.0 |
| Market cap, last price | Nasdaq stock screener API | public endpoint |
| Weekly closes since 2000 | Yahoo Finance via [yfinance](https://github.com/ranaroussi/yfinance) | Yahoo's terms; personal and research use |
| Revenue, net income, cash flow, capex | SEC EDGAR XBRL frames API | public domain |

Yahoo Finance data is not licensed for commercial redistribution. If you fork this for anything commercial, swap in a price source you are licensed to use.

## Run it locally

```sh
python3 -m http.server 8000   # then open http://localhost:8000
```

Opening `index.html` directly from disk won't work, because browsers block `fetch` on `file://`.

## Rebuild the data

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python build.py        # about 3 minutes; writes data.json
```

A GitHub Action rebuilds `data.json` every Saturday and redeploys the site. If any source fails, it deploys the last committed snapshot instead.

## Licence

The code is MIT licensed. Data belongs to its sources, as listed above.
