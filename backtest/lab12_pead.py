"""
Lab 12 (research only): post earnings announcement drift (PEAD).

Edge: after a surprising earnings report the price keeps moving the same way for weeks, because
investors and analysts update slowly (Ball and Brown 1968, Bernard and Thomas 1989; the price
reaction version is Chan, Jegadeesh and Lakonishok 1996 and Brandt et al 2008).

Data (all free):
  * prices: Alpaca daily bars (split and dividend adjusted), S&P 500 members as they were each day.
  * earnings dates: SEC EDGAR 8-K filings with item 2.02 (results of operations), with the time
    EDGAR accepted them. Point in time and official. Only tickers that SEC still maps to a company
    are covered (delisted names mostly are not), so a second event source checks survivorship:
  * volume spikes: a day with 3x the normal volume and no spike in the previous 40 days (works for
    every member, delisted included).
  * earnings surprise (SUE): diluted EPS from SEC XBRL company facts, first reported value, compared
    with the same quarter a year before and scaled by the last 8 such changes.

Signals per event (event day d = the day EDGAR accepted the 8-K):
  EAR  = stock return minus SPY return from the close before d to the close after d (covers both
         before open and after close reports, so no time zone guess is needed).
  SUE  = as above. COMBO = average of the EAR and SUE percentiles.
A signal is "big" when it is above the given percentile of all events in the previous 365 days
(so no future data sets the bar).

Rules: buy at the open two trading days after d (the first open after the EAR window closes),
equal slots (1/K of the sleeve each), hold H trading days and sell at the close, or sell earlier at
the close if the stock is delisted. Optional: only buy when SPY closed above its 200 day average the
day before. Costs 0.10% a side (wider than the bot's usual 0.05% because spreads are wider after
earnings), short borrow 0.5%/yr in the long short version.

Writes results/lab12_pead.md and results/daily_lab12_pead.csv.
"""

import gzip
import json
import os
import pickle
import sys
import time
import traceback

import numpy as np
import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import research_common as R  # noqa: E402
from lab4 import sp500_members  # noqa: E402

SEC_CACHE = os.path.expanduser("~/.btcache/sec")
UA = {"User-Agent": "alpaca-bot research joanchillon@users.noreply.github.com", "Accept-Encoding": "gzip"}
COST = 0.0010
BORROW = 0.005 / 252
PRESET = {"signal": "EAR", "pct": 90, "hold": 40, "slots": 20, "spy": False}     # fixed before any run


# =========================================================================== SEC data

_last = [0.0]


def sec_get(url, cache_name, max_age_days=7, keep=None):
    """keep: function that trims the JSON to what we need before caching (company facts are huge)."""
    p = os.path.join(SEC_CACHE, cache_name)
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < max_age_days * 86400:
        with gzip.open(p, "rb") as f:
            return pickle.load(f)
    for attempt in range(4):
        wait = 0.12 - (time.time() - _last[0])          # SEC asks for at most 10 requests a second
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            r = requests.get(url, headers=UA, timeout=60)
            if r.status_code == 404:
                data = None
                break
            if r.status_code in (429, 403, 503):
                time.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            if keep is not None:
                data = keep(data)
            break
        except Exception as e:
            print("SEC", url, e, flush=True)
            time.sleep(3)
    else:
        return None
    os.makedirs(SEC_CACHE, exist_ok=True)
    with gzip.open(p, "wb") as f:
        pickle.dump(data, f)
    return data


def ticker_ciks():
    j = sec_get("https://www.sec.gov/files/company_tickers.json", "company_tickers.pkl.gz", 30)
    out = {}
    for v in (j or {}).values():
        out[v["ticker"].upper()] = int(v["cik_str"])
    return out


def earnings_dates(cik):
    """8-K filings with item 2.02: list of acceptance timestamps (strings)."""
    def slim(b):
        b = b.get("filings", {}).get("recent", b) if "filings" in b else b
        return {k: b.get(k, []) for k in ("form", "items", "acceptanceDateTime")}

    def slim_main(j):
        return {"filings": {"recent": slim(j), "files": j.get("filings", {}).get("files", [])}}
    j = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", f"sub_{cik}.pkl.gz", keep=slim_main)
    if not j:
        return []
    blocks = [j.get("filings", {}).get("recent", {})]
    for f in j.get("filings", {}).get("files", []):
        if f.get("filingTo", "9999") >= "2015-01-01":
            b = sec_get(f"https://data.sec.gov/submissions/{f['name']}", f"subx_{f['name']}.pkl.gz", 90, keep=slim)
            if b:
                blocks.append(b)
    out = []
    for b in blocks:
        forms, items, acc = b.get("form", []), b.get("items", []), b.get("acceptanceDateTime", [])
        for fm, it, a in zip(forms, items, acc):
            if fm in ("8-K", "8-K/A") and "2.02" in str(it) and a >= "2015":
                out.append(a)
    return sorted(set(out))


def quarterly_eps(cik):
    """First reported diluted EPS per fiscal quarter: Series indexed by period end."""
    def eps_only(j):
        g = j.get("facts", {}).get("us-gaap", {})
        names = ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic")
        return {"facts": {"us-gaap": {k: g[k] for k in names if k in g}}}
    j = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", f"facts_{cik}.pkl.gz", 30, keep=eps_only)
    if not j:
        return None
    g = j.get("facts", {}).get("us-gaap", {})
    facts = None
    for concept in ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"):
        u = g.get(concept, {}).get("units", {})
        facts = u.get("USD/shares")
        if facts:
            break
    if not facts:
        return None
    df = pd.DataFrame(facts)
    if not {"start", "end", "val", "filed"} <= set(df.columns):
        return None
    df["start"], df["end"], df["filed"] = (pd.to_datetime(df[k], errors="coerce") for k in ("start", "end", "filed"))
    df = df.dropna(subset=["start", "end", "filed"])
    df["days"] = (df["end"] - df["start"]).dt.days
    df = df.sort_values("filed").drop_duplicates(["start", "end"], keep="first")    # first reported value
    q = df[(df["days"] >= 80) & (df["days"] <= 100)].set_index("end")["val"]
    q = q[~q.index.duplicated(keep="first")]
    # fourth quarter: full year minus the three quarters inside it
    fy = df[(df["days"] >= 350) & (df["days"] <= 380)]
    extra = {}
    for _, a in fy.iterrows():
        inside = q[(q.index > a["start"]) & (q.index < a["end"] - pd.Timedelta(days=20))]
        if len(inside) == 3 and a["end"] not in q.index:
            extra[a["end"]] = a["val"] - inside.sum()
    if extra:
        q = pd.concat([q, pd.Series(extra)])
    return q.sort_index()


def sue_series(q):
    """Standardized unexpected earnings per quarter end: (EPS - EPS a year ago) / std of last 8 changes."""
    if q is None or len(q) < 9:
        return None
    q = q.sort_index()
    out = {}
    ends = list(q.index)
    for i, e in enumerate(ends):
        # same quarter a year before: an end 350 to 380 days earlier
        prev = [x for x in ends[:i] if 350 <= (e - x).days <= 380]
        if not prev:
            continue
        diffs = []
        for x in ends[:i]:
            p2 = [y for y in ends if 350 <= (x - y).days <= 380]
            if p2:
                diffs.append(q[x] - q[p2[0]])
        diffs = diffs[-8:]
        if len(diffs) < 4:
            continue
        sd = max(np.std(diffs), 0.01)               # at least one cent, so steady earners don't explode
        out[e] = (q[e] - q[prev[0]]) / sd
    return pd.Series(out)


def parse_acceptance(stamps):
    """EDGAR acceptance times: decide whether they are New York time or UTC from the typical hours
    (earnings come out around 7 to 9 in the morning or 4 to 5 in the afternoon New York time)."""
    t = to_ny(stamps, False)
    h = t.dt.hour
    ny_like = h.isin([6, 7, 8, 9, 16, 17]).mean()
    utc_like = h.isin([11, 12, 13, 20, 21, 22]).mean()
    is_utc = utc_like > ny_like
    return to_ny(stamps, is_utc), is_utc, ny_like, utc_like


def to_ny(stamps, is_utc):
    t = pd.to_datetime(pd.Series(stamps).str.replace("Z", "", regex=False).str[:19], errors="coerce").dropna()
    if is_utc:
        t = t.dt.tz_localize("UTC").dt.tz_convert("America/New_York").dt.tz_localize(None)
    return t


# =========================================================================== events

def sec_events(syms, days, member):
    """(sym, event day index) from SEC 8-K item 2.02, plus SUE where available."""
    tick = ticker_ciks()
    rows, missing, stamps_all = [], [], []
    raw = {}
    for k, s in enumerate(syms):
        cik = tick.get(s.upper().replace(".", "-")) or tick.get(s.upper().replace(".", ""))
        if not cik:
            missing.append(s)
            continue
        st = earnings_dates(cik)
        if not st:
            missing.append(s)
            continue
        raw[s] = (cik, st)
        stamps_all += st
        if k % 100 == 0:
            print(f"  SEC {k}/{len(syms)}", flush=True)
    _, is_utc, ny_like, utc_like = parse_acceptance(stamps_all)
    print(f"EDGAR times look like {'UTC' if is_utc else 'New York'} ({ny_like:.0%} NY-like hours, {utc_like:.0%} UTC-like)", flush=True)
    sue_ok = 0
    mem = member.to_numpy()
    mcol = {s: j for j, s in enumerate(member.columns)}
    for s, (cik, st) in raw.items():
        t = to_ny(st, is_utc)
        sue = None
        try:
            sue = sue_series(quarterly_eps(cik))
        except Exception as e:
            print("SUE", s, e, flush=True)
        last = None
        for ts in sorted(t):
            d = ts.normalize()
            if last is not None and (d - last).days < 20:          # amendments and repeats
                continue
            last = d
            i = days.searchsorted(d)
            if i < 1 or i + 2 >= len(days):
                continue
            if s not in mcol or not mem[i, mcol[s]]:
                continue
            sv = np.nan
            if sue is not None and len(sue):
                m = sue[(sue.index >= d - pd.Timedelta(days=75)) & (sue.index <= d - pd.Timedelta(days=5))]
                if len(m):
                    sv = float(m.iloc[-1])
                    sue_ok += 1
            rows.append((s, i, sv))
    ev = pd.DataFrame(rows, columns=["sym", "i", "sue"])
    info = {"mapped": len(raw), "missing": missing, "sue_share": sue_ok / max(len(ev), 1)}
    return ev, info


def volume_events(syms, V, member, ratio=3.0, gap=40):
    rows = []
    med = V.rolling(60, min_periods=40).median().shift(1)
    spike = (V / med) >= ratio
    for s in syms:
        if s not in V:
            continue
        x = spike[s].to_numpy()
        mem = member[s].to_numpy() if s in member else np.zeros(len(x), bool)
        last = -10 ** 9
        for i in np.where(x)[0]:
            if i - last <= gap:
                continue
            last = i
            if mem[i] and i + 2 < len(x):
                rows.append((s, i, np.nan))
    return pd.DataFrame(rows, columns=["sym", "i", "sue"])


def add_ear(ev, C, spy_c):
    col = {s: j for j, s in enumerate(C.columns)}
    c = C.to_numpy()
    sp = spy_c.to_numpy()
    ear = []
    for s, i in zip(ev["sym"], ev["i"]):
        j = col.get(s)
        if j is None or i < 1 or i + 1 >= len(c):
            ear.append(np.nan)
            continue
        a, b = c[i - 1, j], c[i + 1, j]
        ear.append((b / a - 1) - (sp[i + 1] / sp[i - 1] - 1) if a > 0 and b > 0 else np.nan)
    ev = ev.copy()
    ev["ear"] = ear
    return ev.dropna(subset=["ear"])


def rolling_pct(ev, days, col):
    """Percentile of each event's signal among all events in the previous 365 days (past only)."""
    ev = ev.sort_values("i").reset_index(drop=True)
    t = days[ev["i"].to_numpy()]
    v = ev[col].to_numpy()
    out = np.full(len(ev), np.nan)
    lo = 0
    for k in range(len(ev)):
        while t[lo] < t[k] - pd.Timedelta(days=365):
            lo += 1
        past = v[lo:k]
        past = past[~np.isnan(past)]
        if len(past) >= 200 and not np.isnan(v[k]):
            out[k] = (past < v[k]).mean() * 100
    ev[col + "_pct"] = out
    return ev


# =========================================================================== portfolio

def simulate(ev, O, C, spy_ok, score_col, pct, hold, slots, use_spy, side="long", cost=COST, stop=None):
    """Event driven book with K equal slots. Returns (daily returns, trades)."""
    n, cols = C.shape[0], {s: j for j, s in enumerate(C.columns)}
    o, c = O.to_numpy(), C.to_numpy()
    sig = ev.dropna(subset=[score_col])
    if side == "long":
        pick = sig[sig[score_col] >= pct]
    else:
        pick = sig[sig[score_col] <= 100 - pct]
    entries = {}
    for s, i, sc in zip(pick["sym"], pick["i"], pick[score_col]):
        e = i + 2
        if e < n and s in cols:
            entries.setdefault(e, []).append((-sc if side == "long" else sc, s))
    ok = spy_ok.to_numpy()
    sign = 1 if side == "long" else -1
    book = {}                                   # sym -> [j, entry day, entry price, last price]
    ret = np.zeros(n)
    trades = []
    for t in range(n):
        day = 0.0
        # positions held from yesterday: close to close (or to today's close)
        for s, p in list(book.items()):
            j, e0, px0, last = p
            px = c[t, j]
            if np.isnan(px):                    # delisted or halted: out at the last close
                trades.append((s, e0, t - 1, sign * (last / px0 - 1) - 2 * cost))
                del book[s]
                continue
            r = sign * (px / last - 1)
            day += r / slots
            if side == "short":
                day -= BORROW / slots
            p[3] = px
            out = t - e0 + 1 >= hold or (stop is not None and sign * (px / px0 - 1) <= -stop)
            if out:
                day -= cost / slots
                trades.append((s, e0, t, sign * (px / px0 - 1) - 2 * cost))
                del book[s]
        # new buys at today's open
        if t in entries and (not use_spy or ok[t]):
            for _, s in sorted(entries[t]):
                if len(book) >= slots or s in book:
                    continue
                j = cols[s]
                po, pc = o[t, j], c[t, j]
                if not (po > 0 and pc > 0):
                    continue
                day += sign * (pc / po - 1) / slots - cost / slots
                book[s] = [j, t, po, pc]
        ret[t] = day
    r = pd.Series(ret, index=C.index)
    tr = pd.DataFrame(trades, columns=["sym", "entry", "exit", "ret"])
    return r, tr


def exposure_of(tr, n, slots):
    held = np.zeros(n)
    for e, x in zip(tr["entry"], tr["exit"]):
        held[e:x + 1] += 1
    return float((held / slots).mean())


# =========================================================================== main

def main():
    from data import Data
    D = Data()
    t0 = time.time()
    md = ["# Lab 12: post earnings announcement drift (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC. " + __doc__.split("Rules:")[1].split("Writes")[0].strip(), ""]
    series = {}
    base = D.daily(["SPY"])
    spy = base["SPY"][base["SPY"].index >= "2015-01-01"]
    days = spy.index
    member = sp500_members(days)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    C = pd.DataFrame({s: daily[s]["c"] for s in have}).reindex(days).astype(float)
    O = pd.DataFrame({s: daily[s]["o"] for s in have}).reindex(days).astype(float)
    V = pd.DataFrame({s: daily[s]["v"] for s in have}).reindex(days).astype(float)
    member = member.reindex(columns=have, fill_value=False).astype(bool)
    spy_c = spy["c"]
    spy_ok = (spy_c > spy_c.rolling(200).mean()).shift(1).fillna(False)
    spy_r = spy_c.pct_change()
    print(f"prices for {len(have)} of {member.shape[1]} members; {time.time()-t0:.0f}s", flush=True)

    # ---- events
    try:
        ev_sec, info = sec_events(have, days, member)
    except Exception:
        traceback.print_exc()
        ev_sec, info = pd.DataFrame(columns=["sym", "i", "sue"]), {"mapped": 0, "missing": have, "sue_share": 0}
    ev_vol = rolling_pct(add_ear(volume_events(have, V, member), C, spy_c), days, "ear")
    md += ["## Data", "", f"* Prices: {len(have)} S&P 500 members since 2015 (Alpaca), delisted ones included."]
    if len(ev_sec) > 1000:
        ev_sec["i"] = ev_sec["i"].astype(int)
        ev_sec = add_ear(ev_sec, C, spy_c)
        ev_sec = rolling_pct(ev_sec, days, "ear")
        ev_sec = rolling_pct(ev_sec, days, "sue")
        ev_sec["combo"] = ev_sec[["ear_pct", "sue_pct"]].mean(axis=1, skipna=False)
        ev_sec = rolling_pct(ev_sec, days, "combo")
        cov = member[[s for s in have if s not in info["missing"]]].sum().sum() / max(member.sum().sum(), 1)
        md += [f"* SEC earnings dates for {info['mapped']} members ({cov:.0%} of member days), {len(ev_sec)} events; "
               f"SUE for {info['sue_share']:.0%} of them."]
        ev, src = ev_sec, "SEC earnings dates"
    else:
        md += ["* **SEC EDGAR refuses requests from GitHub's servers (HTTP 403), so official earnings dates and EPS "
               "surprises could not be loaded.** Every result below uses the stand in: earnings days found from "
               "trading volume (3x the normal volume, no spike in the previous 40 days). Most such days in S&P 500 "
               "stocks are earnings days, but some are other news (deals, guidance, index changes), and the EPS "
               "surprise (SUE) version of PEAD could not be tested."]
        ev, src = ev_vol, "volume spike days"
    md += [f"* Volume spike events: {len(ev_vol)} (about {len(ev_vol) / max(member.sum().sum() / 252, 1):.1f} per stock per year; "
           "earnings alone would be 4).", ""]
    print(f"events: SEC {len(ev_sec)}, volume {len(ev_vol)}; {time.time()-t0:.0f}s", flush=True)

    # ---- the preset (chosen before running)
    P = PRESET
    col = {"EAR": "ear_pct", "SUE": "sue_pct", "COMBO": "combo_pct"}
    r0, tr0 = simulate(ev, O, C, spy_ok, col[P["signal"]], P["pct"], P["hold"], P["slots"], P["spy"])
    r0 = r0[r0.index >= "2016-06-01"]
    spy_part = spy_r.reindex(r0.index)
    md += ["## Results", "", "Preset fixed before running: " + json.dumps(P) + f". Events: {src}. From mid 2016 (one year of events needed first).", ""]
    md += R.HEAD
    md.append(R.row("PEAD preset (EAR top 10%, hold 40 days, 20 slots)", r0, tr0, exposure_of(tr0, len(days), P["slots"])))
    series["PEAD preset"] = r0

    # signal variants
    variants = {}
    for name, sc in ((("EAR", "ear_pct"), ("SUE", "sue_pct"), ("COMBO (EAR and SUE)", "combo_pct")) if src.startswith("SEC") else ()):
        r, tr = simulate(ev, O, C, spy_ok, sc, 90, 40, 20, False)
        r = r[r.index >= "2016-06-01"]
        variants[name] = r
        md.append(R.row(f"signal {name}, same rules", r, tr, exposure_of(tr, len(days), 20)))
    for ratio, gap in ((2.0, 30), (5.0, 40)):          # how sensitive is the stand in to its own definition?
        evx = rolling_pct(add_ear(volume_events(have, V, member, ratio, gap), C, spy_c), days, "ear")
        rx, trx = simulate(evx, O, C, spy_ok, "ear_pct", 90, 40, 20, False)
        md.append(R.row(f"events = volume {ratio:.0f}x normal ({len(evx)} events)", rx[rx.index >= "2016-06-01"], trx))
    if src.startswith("SEC"):
        rv, trv = simulate(ev_vol, O, C, spy_ok, "ear_pct", 90, 40, 20, False)
        rv = rv[rv.index >= "2016-06-01"]
        md.append(R.row("EAR on volume spike events (survivorship check, delisted included)", rv, trv, exposure_of(trv, len(days), 20)))
        series["PEAD volume events"] = rv
    # long short and the weak side alone
    rs, trs = simulate(ev, O, C, spy_ok, "ear_pct", 90, 40, 20, False, side="short")
    rs = rs[rs.index >= "2016-06-01"]
    md.append(R.row("short the worst 10% (EAR), 40 days", rs, trs))
    ls = 0.5 * r0 + 0.5 * rs
    md.append(R.row("long short, half each", ls))
    series["PEAD long short"] = ls
    for cst in (0.0005, 0.0020):
        rc, trc = simulate(ev, O, C, spy_ok, "ear_pct", 90, 40, 20, False, cost=cst)
        rc = rc[rc.index >= "2016-06-01"]
        md.append(R.row(f"preset with {cst*100:.2f}% a side costs", rc, trc))
    rst, trst = simulate(ev, O, C, spy_ok, "ear_pct", 90, 40, 20, False, stop=0.10)
    md.append(R.row("preset with a 10% stop (at the close)", rst[rst.index >= "2016-06-01"], trst))
    md.append(R.row("SPY buy and hold", spy_part.fillna(0)))
    # top decile excess over the average event: is the edge in the signal or just in owning stocks?
    rall, trall = simulate(ev, O, C, spy_ok, "ear_pct", 0, 40, 60, False)
    md.append(R.row("control: buy every earnings event, 60 slots", rall[rall.index >= "2016-06-01"], trall))
    md.append("")

    # ---- event study: average excess return by EAR decile (does the drift exist at all?)
    try:
        cc = C.to_numpy()
        sp = spy_c.to_numpy()
        colj = {s: j for j, s in enumerate(C.columns)}
        rows = []
        for s, i, p in zip(ev["sym"], ev["i"], ev["ear_pct"]):
            if np.isnan(p) or i + 42 >= len(cc):
                continue
            j = colj[s]
            a, b = cc[i + 1, j], cc[i + 41, j]
            if a > 0 and b > 0:
                rows.append((min(int(p // 10), 9), (b / a - 1) - (sp[i + 41] / sp[i + 1] - 1)))
        es = pd.DataFrame(rows, columns=["decile", "x"]).groupby("decile")["x"].agg(["mean", "count"])
        md += [f"## Does the drift exist? Next 40 day return minus SPY, by reaction decile ({src})", "",
               "| reaction decile (1 = worst) | " + " | ".join(str(d + 1) for d in es.index) + " |",
               "|---|" + "---|" * len(es),
               "| average next 40 days vs SPY | " + " | ".join(f"{v*100:+.1f}%" for v in es["mean"]) + " |",
               "| events | " + " | ".join(str(int(v)) for v in es["count"]) + " |", ""]
    except Exception:
        traceback.print_exc()

    # ---- parameter grid and walk forward
    grid = {}
    for sig in (("ear_pct", "combo_pct") if src.startswith("SEC") else ("ear_pct",)):
        for pct in (80, 90):
            for hold in (10, 20, 40, 60):
                for slots in (10, 20):
                    for use_spy in (False, True):
                        r, _ = simulate(ev, O, C, spy_ok, sig, pct, hold, slots, use_spy)
                        grid[f"{sig[:-4]} p{pct} h{hold} k{slots}{' spy' if use_spy else ''}"] = r[r.index >= "2016-06-01"]
    spy_sh = R.full_stats(spy_part.fillna(0))["sharpe"]
    wf, picks = R.walk_forward(grid, 2019, look=2)
    md += ["## Robustness", "", "Grid: " + R.grid_summary(grid, spy_sh), "",
           "Walk forward (each year uses the best setting of the previous 2 years, 2019 on):", ""] + R.HEAD
    md.append(R.row("walk forward", wf))
    md.append(R.row("preset, same years", r0[r0.index >= "2019-01-01"], tr0[days[tr0["entry"]] >= "2019-01-01"] if len(tr0) else tr0))
    md.append(R.row("SPY, same years", spy_part[spy_part.index >= "2019-01-01"].fillna(0)))
    md += ["", "Picks: " + ", ".join(f"{y}: {p}" for y, p in picks.items()), ""]
    series["PEAD walk forward"] = wf
    # sensitivity table: Sharpe by hold and percentile (EAR, 20 slots, no filter)
    tab = pd.DataFrame({h: {p: R.full_stats(grid[f"ear p{p} h{h} k20"])["sharpe"] for p in (80, 90)} for h in (10, 20, 40, 60)})
    tab.index.name = "percentile \\ hold days"
    md += ["Sharpe by hold and percentile (EAR, 20 slots):", "", R.to_md(tab.round(2)), ""]
    md += ["Luck checks on the preset: " + R.luck_line(r0, R.TRIALS_BEFORE + len(grid)), ""]

    # ---- market conditions
    md += ["## Market conditions", ""]
    R.episodes_table({"PEAD preset": r0, "PEAD long short": ls, "SPY": spy_part.fillna(0)}, md)
    md += ["Per year, preset: " + R.per_year(r0), "", "Per year, SPY: " + R.per_year(spy_part.fillna(0)), ""]
    # early vs late half
    half = r0.index[len(r0) // 2]
    md += [f"First half (to {half:%Y-%m}): {R.full_stats(r0[r0.index < half])['sharpe']:.2f} Sharpe; "
           f"second half: {R.full_stats(r0[r0.index >= half])['sharpe']:.2f}.", ""]

    # ---- fit with the bot
    R.bot_comparison("PEAD preset", r0, md, spy_r)
    R.bot_comparison("PEAD long short", ls, md, spy_r)
    if len(tr0):
        tr0.assign(entry=days[tr0["entry"]], exit=days[tr0["exit"]]).to_csv(
            os.path.join(R.OUT, "trades_lab12_pead.csv"), index=False, float_format="%.5g")
    R.save("lab12_pead", md, series)
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
