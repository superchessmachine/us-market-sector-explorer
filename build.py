#!/usr/bin/env python3
"""Build data.json (served beside index.html) for the US Market Sector Explorer.

Members + GICS sub-industry: Wikipedia (S&P 500/400/600, Nasdaq-100); Dow: slickcharts.
Market value now: Nasdaq screener. Weekly split-adjusted closes since 2000: Yahoo (yfinance).
Revenue / net income by calendar-fit fiscal year: SEC XBRL frames API.
Run: .venv/bin/python build.py   (takes ~5 min, ends with a self-check vs the real S&P 500)
"""
import io, json, os, re, time
import numpy as np, pandas as pd, requests, yfinance as yf

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
SEC = {"User-Agent": "market-explorer research script", "Accept-Encoding": "gzip, deflate"}
FY = 2025  # ponytail: latest fiscal year; bump when FY2026 10-Ks are all filed (~Mar 2027)
BENCH = {"5": "^GSPC", "4": "^SP400", "6": "^SP600", "N": "^NDX", "D": "^DJI"}
ICB2GICS = {"Technology": "Information Technology", "Telecommunications": "Communication Services",
            "Basic Materials": "Materials"}
DOW_FALLBACK = "AAPL AMGN AMZN AXP BA CAT CRM CSCO CVX DIS GS HD HON IBM JNJ JPM KO MCD MMM MRK MSFT NKE NVDA PG SHW TRV UNH V VZ WMT".split()


def get(url, hdr=UA):
    for i in range(6):
        r = requests.get(url, headers=hdr, timeout=90)
        if r.status_code != 429:
            r.raise_for_status()
            return r
        time.sleep(15 * (i + 1))
    r.raise_for_status()


def wiki(slug):
    return pd.read_html(io.StringIO(get("https://en.wikipedia.org/wiki/" + slug).text), extract_links="body")[0]


def cell(v):
    return v[0] if isinstance(v, tuple) else v


norm = lambda n: re.sub(r"[^a-z]", "", re.sub(r"\b(inc|incorporated|corp|corporation|co|company|holdings?|group|plc|ltd|the|class [a-z])\b", "", str(n).lower()))
stem = lambda name: re.sub(r"\s*\(?(Class|Series) [A-Z]\)?.*$", "", str(name)).strip().lower()

# 1. members ------------------------------------------------------------------
rows = []
for flag, slug in [("5", "List_of_S%26P_500_companies"), ("4", "List_of_S%26P_400_companies"),
                   ("6", "List_of_S%26P_600_companies")]:
    for _, r in wiki(slug).iterrows():
        links = " ".join(v[1] or "" for v in r.values if isinstance(v, tuple))
        cik = cell(r.get("CIK")) if "CIK" in r else None
        if not cik:
            m = re.search(r"CIK=0*(\d+)\b", links)
            cik = m and m[1]
        rows.append(dict(t=cell(r["Symbol"]).strip(), n=cell(r["Security"]), s=cell(r["GICS Sector"]),
                         u=cell(r["GICS Sub-Industry"]), cik=int(cik) if cik and str(cik).isdigit() else None, ix=flag))
    time.sleep(3)
spx_t = {r["t"] for r in rows}
for _, r in wiki("List_of_NASDAQ-100_companies").iterrows():
    t = cell(r["Ticker"]).strip()
    if t in spx_t:
        rows.append(dict(t=t, ix="N"))
    else:  # foreign / non-S&P members: ICB labels mapped onto GICS sector names
        ind = cell(r[[c for c in r.index if c.startswith("ICB Industry")][0]])
        sub = cell(r[[c for c in r.index if c.startswith("ICB Subsector")][0]])
        rows.append(dict(t=t, n=cell(r["Company"]), s=ICB2GICS.get(ind, ind), u=sub, cik=None, ix="N"))
try:
    dow = pd.read_html(io.StringIO(get("https://www.slickcharts.com/dowjones").text))[0]["Symbol"].tolist()
    assert len(dow) == 30
except Exception as e:
    print("Dow list fetch failed, using built-in list:", e)
    dow = DOW_FALLBACK
rows += [dict(t=t, ix="D") for t in dow]

scr = {x["symbol"].replace("/", "."): x for x in
       get("https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&download=true").json()["data"]["rows"]}
num = lambda s: float(re.sub(r"[^\d.]", "", s) or 0)

# 2. one record per company (dual-class tickers merged, keep the most traded class)
info = {}
for r in rows:  # first full row per ticker wins (S&P 500 before 400/600/NDX)
    if "s" in r and r["t"] not in info:
        info[r["t"]] = dict(r)
flags = {}
for r in rows:
    flags.setdefault(r["t"], set()).add(r["ix"])
comp = {}
for t, r in info.items():
    key = r["cik"] or stem(r["n"])
    comp.setdefault(key, []).append(t)
recs = []
for key, ts in comp.items():
    ts.sort(key=lambda t: -num(scr.get(t, {}).get("volume", "0")))
    t = ts[0]
    r = info[t]
    s = scr.get(t, {})
    mc, last = num(s.get("marketCap", "0")), num(s.get("lastsale", "0"))
    recs.append(dict(t=t, a=ts[1:], n=r["n"], s=r["s"], u=r["u"], cik=r["cik"],
                     ix="".join(sorted(set().union(*(flags[x] for x in ts)))),
                     sh=mc / last if mc and last else 0.0, last=last))
print(len(recs), "companies;", sum(not r["sh"] for r in recs), "without market value")

# 2b. S&P 500 members since 2000, including those that left -----------------------------------
# Who was in when: github.com/fja05680/sp500 (MIT). Names, industries and SEC ids of past members:
# Wikipedia's list as it stood each January (CC BY-SA), plus its change log (last kept on the page in Dec 2025).
WAPI, WUA = "https://en.wikipedia.org/w/api.php", {"User-Agent": "market-explorer research script (github.com/superchessmachine/us-market-sector-explorer)"}
os.makedirs("data/wiki_cache", exist_ok=True)


def snapshot(day):  # the page as of `day`, every table on it; cached, since old versions never change
    path = f"data/wiki_cache/sp500_{day}.html"
    if not os.path.exists(path):
        q = lambda **p: get(WAPI + "?" + "&".join(f"{k}={v}" for k, v in dict(format="json", formatversion=2, **p).items()), WUA).json()
        rid = q(action="query", prop="revisions", titles="List_of_S%26P_500_companies", rvlimit=1, rvstart=day + "T00:00:00Z",
                rvdir="older", rvprop="ids")["query"]["pages"][0]["revisions"][0]["revid"]
        open(path, "w").write(q(action="parse", oldid=rid, prop="text")["parse"]["text"]); time.sleep(1)
    return pd.read_html(path, flavor="lxml")


col = lambda t, *keys: next((c for c in t.columns if any(k in " ".join(map(str, c if isinstance(c, tuple) else [c])) for k in keys)), None)
past = {}  # (ticker, year) -> name, sector, sub-industry, CIK as listed that January
for y in range(2009, int(time.strftime("%Y")) + 1):
    t = snapshot(f"{y}-01-01")[0]
    ct, cn, cs, cu, cc = col(t, "Symbol", "Ticker"), col(t, "Security", "Company"), col(t, "GICS Sector"), col(t, "Sub"), col(t, "CIK")
    for _, r in t.iterrows():
        c = pd.to_numeric(r[cc], errors="coerce") if cc else np.nan
        past[(str(r[ct]).strip(), y)] = dict(n=r[cn], s=r[cs], u=r[cu] if cu else None, cik=int(c) if c == c else None)
log = next(t for t in snapshot("2026-01-01") if col(t, "Reason"))
log.columns = ["date", "add_t", "add_n", "rem_t", "rem_n", "why"]
log["d"] = pd.to_datetime(log["date"], errors="coerce")
iv = pd.read_csv(io.StringIO(get("https://raw.githubusercontent.com/fja05680/sp500/master/sp500_ticker_start_end.csv").text))
iv = iv[iv.end_date.isna() | (iv.end_date >= "2000-01-01")]
byT = {t: r for r in recs for t in [r["t"]] + r["a"]}
byC = {r["cik"]: r for r in recs if r["cik"]}
byN = {}
for r in recs:
    byN.setdefault(norm(r["n"]), []).append(r)
STOP = {"inc", "incorporated", "corp", "corporation", "co", "company", "companies", "holdings", "holding", "group", "plc", "ltd",
        "the", "class", "a", "b", "and", "of", "international", "intl", "new"}
tok = lambda n: [w for w in re.sub(r"[^a-z0-9]+", " ", str(n).lower()).split() if w not in STOP]
same = lambda x, y: bool(tok(x)) and bool(tok(y)) and tok(x)[0] == tok(y)[0]  # ponytail: first-word match; catches reused tickers
gone_spans = []  # (start, end, who) for past members with no price history we can trust
for _, x in iv.iterrows():
    t, a, b = x.ticker, x.start_date, x.end_date if isinstance(x.end_date, str) else None
    ys = range(max(int(a[:4]) + 1, 2009), int((b or "2100")[:4]) + 1)  # Januaries inside the membership
    info = next((past[(t, y)] for y in reversed(ys) if (t, y) in past), {})
    gone = log[(log.rem_t.fillna("").astype(str).map(lambda r: bool(r) and t.startswith(r))) & ((log.d - pd.Timestamp(b or "2100")).abs() <= pd.Timedelta(days=12))] if b else log[:0]
    if b and not len(gone):  # ticker changed before it left (e.g. YHOO -> AABA): the only removal logged that week
        g2 = log[(log.d - pd.Timestamp(b)).abs() <= pd.Timedelta(days=4)]
        gone = g2 if len(g2) == 1 and str(g2.rem_t.iloc[0]) != "nan" else gone
    name = info.get("n") or (gone.rem_n.iloc[0] if len(gone) else None)
    why = re.sub(r"\[\d+\]", "", str(gone.why.iloc[0])) if len(gone) else ""
    who = dict(t=t, n=name or t, s=info.get("s") or "", why=why)
    r = byC.get(info.get("cik")) if info.get("cik") else None
    if r is None and t in byT and (b is None or not name or same(name, byT[t]["n"])):
        r = byT[t]  # same ticker, and either still a member, or the same company by name, or no name to check (90% price test below)
    if r is None and name and len(byN.get(norm(name), [])) == 1:
        r = byN[norm(name)][0]  # renamed ticker, same company name
    if r is None and name and t in scr and same(name, scr[t]["name"]):  # left the index but still listed under its ticker
        mc, last = num(scr[t].get("marketCap", "0")), num(scr[t].get("lastsale", "0"))
        sec = info.get("s") or "Unclassified"
        r = dict(t=t, a=[], n=name, s=sec, u=info.get("u") or f"{sec}, industry not recorded", cik=info.get("cik"), ix="",
                 sh=mc / last if mc and last else 0.0, last=last, ex=True, why=why)
        recs.append(r); byT[t] = r
    if r is None:
        gone_spans.append((a, b, who)); continue
    r.setdefault("iv", []).append((a, b, who))
print(sum(bool(r.get("ex")) for r in recs), "former S&P 500 members still listed;", len(gone_spans), "spans with no trusted prices;",
      sum("5" in r["ix"] and not r.get("iv") for r in recs), "current members without history:",
      [r["t"] for r in recs if "5" in r["ix"] and not r.get("iv")])

# 3. weekly prices -------------------------------------------------------------
ysym = lambda t: t.replace(".", "-")
syms = [ysym(r["t"]) for r in recs] + list(BENCH.values())
px = []
for i in range(0, len(syms), 200):
    px.append(yf.download(syms[i:i + 200], start="2000-01-01", interval="1wk", auto_adjust=False,
                          progress=False, threads=True)["Close"])
px = pd.concat(px, axis=1, sort=True)
exT = {ysym(r["t"]) for r in recs if r.get("ex")}  # former members: most are delisted, no point retrying
miss = [x for x in syms if (x not in px or px[x].isna().all()) and x not in exT]  # yfinance's 1wk mode chokes on some dividend dates
if miss:
    px = pd.concat([px.drop(columns=[m for m in miss if m in px]),
                    yf.download(miss, start="2000-01-01", interval="1d", auto_adjust=False, progress=False)["Close"]], axis=1, sort=True)
px = px.resample("W-FRI").last().ffill()  # one bar per week (Yahoo dates new listings oddly); pre-listing stays NaN
dates = [d.strftime("%Y-%m-%d") for d in px.index]
# split history (monthly bars carry the split ratio), to put old SEC share counts on today's split basis
spl = pd.concat([yf.download(syms[i:i + 200], start="2000-01-01", interval="1mo", actions=True, auto_adjust=False,
                             progress=False, threads=True)["Stock Splits"] for i in range(0, len(syms), 200)], axis=1)

# 4. fundamentals by year (SEC frames: one call per tag-year; XBRL starts 2009 big / 2011 small filers)
YEARS = list(range(2009, FY + 1))
os.makedirs("data/sec_cache", exist_ok=True)
NAMES = {}  # cik -> SEC entity name, from the latest year's frames (for the name-match fallback)


def frame(tag, y, ns="us-gaap", unit="USD", per=""):
    path = f"data/sec_cache/{tag}_CY{y}{per}.json"
    if y <= FY - 2 and os.path.exists(path):  # ponytail: years 2+ back don't change; delete data/sec_cache to refetch
        return {int(k): v for k, v in json.load(open(path)).items()}
    for i in range(4):
        try:
            data = get(f"https://data.sec.gov/api/xbrl/frames/{ns}/{tag}/{unit}/CY{y}{per}.json", SEC).json()["data"]
            break
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                data = []; break  # tag never used that year
            print("SEC retry", tag, y, e); time.sleep(5 * (i + 1))
    else:
        raise RuntimeError(f"SEC frame {tag} CY{y} failed")
    if y == FY:
        for d in data: NAMES.setdefault(d["cik"], d["entityName"])
    out = {d["cik"]: [d["val"], d["end"]] if per else d["val"] for d in data}  # instants keep their date
    if y <= FY - 2:
        json.dump(out, open(path, "w"))
    return out


def series(tags):
    """cik -> values over YEARS; the tag a company uses most is primary, other tags fill its gaps."""
    F = {(t, y): frame(t, y) for t in tags for y in YEARS}
    def get_(c):
        if not c:
            return [np.nan] * len(YEARS)
        cover = [sum(c in F[(t, y)] for y in YEARS) for t in tags]
        order = sorted(range(len(tags)), key=lambda i: -cover[i])
        return [next((F[(tags[i], y)][c] for i in order if c in F[(tags[i], y)]), np.nan) for y in YEARS]
    return get_


def cik_for(t):  # SEC entity search, exact "(TICKER)" match
    hits = get(f"https://efts.sec.gov/LATEST/search-index?keysTyped={t}", SEC).json()["hits"]["hits"]
    return next((int(h["_id"]) for h in hits if re.search(rf"\((?:[^)]*, )?{re.escape(t)}(?:, [^)]*)?\)$", h["_source"]["entity"])), None)


for r in recs:
    if not r["cik"] and not (r.get("ex") and (ysym(r["t"]) not in px or px[ysym(r["t"])].isna().all())):
        r["cik"] = cik_for(r["t"]); time.sleep(0.15)
print("companies still without SEC id:", [r["t"] for r in recs if not r["cik"]])

REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue",
       "InterestAndDividendIncomeOperating"]  # last = banks: gross interest income
revS = series(REV)
niS = series(["NetIncomeLoss", "ProfitLoss"])
# free cash flow = operating cash flow - capital spending
ocfS = series(["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"])
capS = series(["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements",
               "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToAcquireRealEstate"])
byname = {}
for c, nm in NAMES.items():
    byname.setdefault(norm(nm), set()).add(c)
fin = lambda xs: any(np.isfinite(x) for x in xs)
for r in recs:  # SEC id with no filings (e.g. a new holding company): fall back to an exact name match
    if not fin(revS(r["cik"]) + niS(r["cik"])) and len(byname.get(norm(r["n"]), ())) == 1:
        r["cik"] = next(iter(byname[norm(r["n"])])); print("SEC id by name:", r["t"], r["cik"])

# shares outstanding from each year's first-quarter cover page (Feb-May filings); cover pages are never restated,
# so each count is on the split basis of its own date. XBRL cover data starts in 2010.
SHY = list(range(2010, FY + 2))
shF = {y: frame("EntityCommonStockSharesOutstanding", y, "dei", "shares", "Q1I") for y in SHY}
for y in SHY:  # no cover in Feb-May (odd fiscal years) -> the one from the quarter before
    for c, v in frame("EntityCommonStockSharesOutstanding", y - 1, "dei", "shares", "Q4I").items():
        shF[y].setdefault(c, v)


def shares_hist(c, col, now):
    if col not in spl or spl[col].isna().all():
        return None  # no split history from Yahoo: old counts can't be trusted
    ev = [(d, v) for d, v in spl[col].items() if v and v != 1]
    a = []
    for y in SHY:
        val, end = shF[y].get(c, (None, None))
        a.append(val * np.prod([v for d, v in ev if d > pd.Timestamp(end)]) if val else np.nan)
    last = next((x for x in reversed(a) if np.isfinite(x)), np.nan)
    if not np.isfinite(last):
        return None  # e.g. several share classes, which cover pages tag by class
    r = last / now if now else 1.0  # no count today (former member off the exchanges): nothing to check against
    # ponytail: 0.3-3.3x of today's count passes (mergers, spin-offs); farther off means a missed split or wrong SEC id
    if not 0.3 < r < 3.3:
        return None
    if not 0.6 < r < 1.67:
        print(f"  share count moved since last cover: {col} {r:.2f}x")
    return a


# 5. assemble -------------------------------------------------------------------
sig = lambda x, d=5: None if x is None or not np.isfinite(x) else float(f"{x:.{d}g}")
# ponytail: prices at 4 sig figs keep the 26y file ~10 MB; chain-linked ratios telescope, so rounding doesn't compound
out, dropped, noSh, miss = [], [], [], []
wk = lambda d: int(np.searchsorted(px.index, pd.Timestamp(d))) if d else len(px)  # first week on/after d
miss += [dict(who, m=[[wk(a), wk(b)]]) for a, b, who in gone_spans if wk(b) > wk(a)]
for r in recs:
    col = ysym(r["t"])
    p = px[col].to_numpy() if col in px else np.full(len(px), np.nan)
    m = []
    for a, b, who in r.get("iv", []):  # S&P 500 membership spans, as week indices; a span with no prices is another company
        i, j = wk(a), wk(b)
        if j > i and np.isfinite(p[i:j]).mean() >= (0.5 if b is None else 0.9):  # open span: IPO dates can lag
            m.append([i, j])
        elif j > i:
            miss.append(dict(who, m=[[i, j]]))
    if r.get("ex") and not m:
        continue  # a former member with no usable prices: listed as missing above
    if np.isfinite(p).sum() < 4:
        dropped.append(r["t"]); continue
    if r["last"] and abs(p[np.isfinite(p)][-1] / r["last"] - 1) > 0.25:
        print("price mismatch, market value zeroed:", r["t"], p[np.isfinite(p)][-1], r["last"])
        r["sh"] = 0.0
    c = r["cik"]
    sy = shares_hist(c, col, r["sh"])
    if sy is None: noSh.append(r["t"])
    if not r["sh"] and sy:  # former member no longer on Nasdaq's screener: its last SEC share count
        r["sh"] = next((x for x in reversed(sy) if np.isfinite(x)), 0.0)
    oc, cp = ocfS(c), capS(c)
    # ponytail: no capex tag -> treated as 0 (mostly banks/insurers, where FCF means little anyway)
    fh = [o - (x if np.isfinite(x) else 0) for o, x in zip(oc, cp)]
    m4 = lambda xs: [sig(x / 1e6, 4) for x in xs]  # $M
    out.append(dict(t=r["t"], a=r["a"], n=r["n"], s=r["s"], u=r["u"], ix=r["ix"],
                    sh=sig(r["sh"] / 1e6),                       # shares, millions
                    sy=sy and [sig(x / 1e6, 4) for x in sy],      # past shares, millions, from SY0
                    rh=m4(revS(c)), nh=m4(niS(c)), fh=m4(fh), oc=sig(oc[-1] / 1e6),  # yearly revenue, net income, FCF
                    p=[sig(x, 4) for x in p], **({"m": m} if m else {}), **({"ex": 1, "why": r["why"]} if r.get("ex") else {})))
print("dropped (no Yahoo prices):", dropped)
print(len(noSh), "without usable past share counts (page holds today's count):", noSh[:40])
print(sum("ex" in o for o in out), "former S&P 500 members kept;", len(miss), "membership spans without prices, e.g.",
      [(x["t"], x["n"]) for x in miss[:12]])
meta = dict(dates=dates, fy=FY, y0=YEARS[0], sy0=SHY[0], asof=dates[-1], miss=miss,
            bench={k: [sig(x) for x in px[v].to_numpy()] for k, v in BENCH.items()})

# 6. self-check: rebuilt cap-weighted S&P 500 should track the real one week to week
spx = [o for o in out if "5" in o["ix"] and o["sh"]]
P = np.array([[np.nan if v is None else v for v in o["p"]] for o in spx]) * np.array([o["sh"] for o in spx])[:, None]
ok = np.isfinite(P[:, 1:]) & np.isfinite(P[:, :-1])
mine = np.where(ok, P[:, 1:], 0).sum(0) / np.where(ok, P[:, :-1], 0).sum(0) - 1
real = np.diff(np.array(meta["bench"]["5"], float)) / np.array(meta["bench"]["5"][:-1], float)
corr = np.corrcoef(mine, real)[0, 1]
print(f"weekly return corr vs ^GSPC = {corr:.4f}; whole span: rebuilt {np.prod(1 + mine) - 1:+.0%} vs real {np.prod(1 + real) - 1:+.0%}")
assert corr > 0.97, "rebuilt S&P 500 does not track the real index"
meta["check"] = dict(rebuilt=float(np.prod(1 + mine) - 1), real=float(np.prod(1 + real) - 1))  # shown on the page
with open("data.json", "w") as f:
    f.write("[\n" + ",\n".join(json.dumps(x, separators=(",", ":")) for x in [meta] + out) + "\n]\n")
print(f"wrote {len(out)} companies x {len(dates)} weeks; with FY{FY} revenue: {sum(o['rh'][-1] is not None for o in out)}, FCF: {sum(o['fh'][-1] is not None for o in out)}")
for o in out:
    if o["t"] in ("AAPL", "NVDA", "XOM", "JPM"):
        print(o["t"], "shares M by year from", SHY[0], o["sy"])
        print(o["t"], "revenue $B by year:", [None if v is None else round(v / 1e3) for v in o["rh"]], "FCF:", [None if v is None else round(v / 1e3) for v in o["fh"]][-4:])
