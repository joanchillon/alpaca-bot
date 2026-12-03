"""The five strategies. Each one gets the run context and acts on its own symbols."""

import math
from datetime import date, datetime, time, timedelta

import settings as S
from indicators import atr, parse_occ, rsi, sma


def _t(hm):
    return time(*hm)


# ======================================================================= day trading

def orb_signal(bars, now_et, et):
    """Opening range breakout on 5 minute bars from today. Returns dict or None."""
    today = now_et.date()
    open_dt = datetime.combine(today, time(9, 30), et)
    or_end = open_dt + timedelta(minutes=15)
    done = [b for b in bars if b["t"].astimezone(et).date() == today
            and b["t"] + timedelta(minutes=5) <= now_et and b["t"] >= open_dt]
    opening = [b for b in done if b["t"] < or_end]
    after = [b for b in done if b["t"] >= or_end]
    if len(opening) < 3 or not after:
        return None
    hi = max(b["h"] for b in opening)
    lo = min(b["l"] for b in opening)
    rng = (hi - lo) / hi
    if not (S.DAY_MIN_RANGE <= rng <= S.DAY_MAX_RANGE):
        return None
    last = after[-1]
    price = last["c"]
    if price <= hi or price > hi * (1 + S.DAY_MAX_EXTENSION):
        return None
    vol = sum(b["v"] for b in done)
    vwap = sum((b["h"] + b["l"] + b["c"]) / 3 * b["v"] for b in done) / vol if vol else price
    if price < vwap:
        return None
    avg_v = sum(b["v"] for b in done[:-1]) / max(len(done) - 1, 1)
    if last["v"] < avg_v:
        return None
    stop = lo
    return {"price": price, "stop": stop, "high": hi, "target": price + S.DAY_TARGET_R * (price - stop),
            "strength": last["v"] / avg_v if avg_v else 1}


def day_trade(ctx):
    if not ctx.market_open:
        return
    t = ctx.now_et.time()
    mine = ctx.positions_of("day")
    if t >= _t(S.DAY_EXIT_AT):
        for sym in mine:
            ctx.close("day", sym, "end of day exit")
        return
    if ctx.paused or not (_t(S.DAY_ENTRY_START) <= t <= _t(S.DAY_ENTRY_END)):
        return
    today = str(ctx.now_et.date())
    done = ctx.state.setdefault("day_traded", {})
    if done.get("date") != today:
        done.clear()
        done.update(date=today, symbols=[])
    slots = S.DAY_MAX_POSITIONS - len(mine) - len([s for s in S.DAY_UNIVERSE if ctx.has_open_order(s) and s not in mine])
    if slots <= 0:
        return
    start = datetime.combine(ctx.now_et.date(), time(9, 30), ctx.et)
    bars = ctx.api.stock_bars(S.DAY_UNIVERSE, "5Min", start)
    cands = []
    for sym in S.DAY_UNIVERSE:
        if sym in mine or sym in done["symbols"] or ctx.has_open_order(sym):
            continue
        sig = orb_signal(bars.get(sym, []), ctx.now_et, ctx.et)
        if sig:
            cands.append((sig["strength"], sym, sig))
    cands.sort(reverse=True)
    budget = ctx.equity * S.ALLOC["day"]
    for _, sym, sig in cands[:slots]:
        slot = ctx.available("day") / max(slots, 1)
        risk = budget * S.DAY_RISK_PCT
        per_share = sig["price"] - sig["stop"]
        qty = math.floor(min(slot / sig["price"], risk / per_share))
        if qty < 1:
            continue
        ok = ctx.buy("day", sym, qty=qty, est_price=sig["price"],
                     reason=f"broke 15 min high {sig['high']:.2f}, stop {sig['stop']:.2f}, target {sig['target']:.2f}",
                     order_class="bracket",
                     take_profit={"limit_price": round(sig["target"], 2)},
                     stop_loss={"stop_price": round(sig["stop"], 2)})
        if ok:
            done["symbols"].append(sym)
            slots -= 1


# ======================================================================= daily + swing

def _daily_closes(ctx, symbols):
    """Daily bars with today's bar set to the latest price (decisions are made near the close)."""
    key = ("daily_bars", tuple(symbols))
    if key in ctx.cache:
        return ctx.cache[key]
    bars = ctx.api.history_bars(symbols, "1Day", ctx.now - timedelta(days=420), ctx.now)
    last = ctx.api.latest_prices(symbols)
    today = ctx.now_et.date()
    out = {}
    for sym in symbols:
        b = [dict(x) for x in bars.get(sym, [])]
        if sym in last:
            if b and b[-1]["t"].astimezone(ctx.et).date() == today:
                b[-1]["c"] = last[sym]
                b[-1]["h"] = max(b[-1]["h"], last[sym])
                b[-1]["l"] = min(b[-1]["l"], last[sym])
            else:
                p = last[sym]
                b.append({"t": ctx.now, "o": p, "h": p, "l": p, "c": p, "v": 0})
        out[sym] = b
    ctx.cache[key] = out
    return out


def spy_uptrend(ctx):
    """SPY's latest price above its 200 day average (entries only happen when it is)."""
    closes = [b["c"] for b in _daily_closes(ctx, ["SPY"]).get("SPY", [])]
    s200 = sma(closes, 200)
    return bool(s200 and closes[-1] > s200)


def spy_overheated(ctx):
    """SPY more than DAILY_SPY_MAX_ABOVE above its 200 day average."""
    closes = [b["c"] for b in _daily_closes(ctx, ["SPY"]).get("SPY", [])]
    s200 = sma(closes, 200)
    return bool(s200 and S.DAILY_SPY_MAX_ABOVE and closes[-1] > s200 * (1 + S.DAILY_SPY_MAX_ABOVE))


def daily_exit(closes, entry_price, held_days):
    c = closes[-1]
    s5 = sma(closes, 5)
    if s5 and c > s5:
        return "closed above 5 day average"
    if S.DAILY_MAX_HOLD_DAYS and held_days >= S.DAILY_MAX_HOLD_DAYS:
        return f"held {held_days} days"
    if S.DAILY_STOP and entry_price and c < entry_price * (1 - S.DAILY_STOP):
        return "emergency stop"
    return None


def daily_entry(closes):
    s200 = sma(closes, 200)
    r = rsi(closes, 2)
    if s200 and r is not None and closes[-1] > s200 and r < S.DAILY_RSI_BUY:
        return r
    return None


def daily(ctx):
    if not ctx.market_open or not ctx.due("daily", S.EOD_WINDOW):
        return
    entries = ctx.state.setdefault("daily_entries", {})
    mine = ctx.positions_of("daily")
    data = _daily_closes(ctx, S.DAILY_UNIVERSE)
    today = ctx.now_et.date()
    for sym, pos in mine.items():
        closes = [b["c"] for b in data.get(sym, [])]
        if not closes:
            continue
        since = entries.get(sym, str(today))
        held = _trading_days_between(data[sym], date.fromisoformat(since), ctx.et)
        why = daily_exit(closes, float(pos["avg_entry_price"]), held)
        if why:
            ctx.close("daily", sym, why)
            entries.pop(sym, None)
    for sym in list(entries):
        if sym not in mine:
            entries.pop(sym)
    if not ctx.paused and (not S.DAILY_SPY_FILTER or spy_uptrend(ctx)) and not spy_overheated(ctx):
        slots = S.DAILY_MAX_POSITIONS - len(ctx.positions_of("daily"))
        cands = []
        for sym in S.DAILY_UNIVERSE:
            if sym in ctx.positions or ctx.has_open_order(sym) or sym in ctx.day_today:
                continue
            closes = [b["c"] for b in data.get(sym, [])]
            r = daily_entry(closes)
            if r is not None:
                cands.append((r, sym, closes[-1]))
        cands.sort()
        for r, sym, price in cands[:max(slots, 0)]:
            slot = min(ctx.available("daily"), ctx.equity * S.ALLOC["daily"] / S.DAILY_MAX_POSITIONS)
            qty = math.floor(slot / price)
            if qty >= 1 and ctx.buy("daily", sym, qty=qty, est_price=price, reason=f"RSI(2) {r:.1f}, above 200 day avg"):
                entries[sym] = str(today)
    ctx.mark_done("daily")


def _trading_days_between(bars, since, et):
    return sum(1 for b in bars if b["t"].astimezone(et).date() > since)


def swing_entry(bars):
    closes = [b["c"] for b in bars]
    if len(closes) < max(S.SWING_ENTRY_DAYS + 1, 65):
        return None
    high = max(closes[-S.SWING_ENTRY_DAYS - 1:-1])
    if closes[-1] > high:
        return closes[-1] / closes[-64] - 1 if len(closes) > 64 else 0   # 3 month momentum, for ranking
    return None


def swing_exit(bars, peak):
    closes = [b["c"] for b in bars]
    low = min(closes[-S.SWING_EXIT_DAYS - 1:-1])
    if closes[-1] < low:
        return f"{S.SWING_EXIT_DAYS} day low"
    a = atr(bars, 14) if S.SWING_ATR_STOP else None
    if a and closes[-1] < peak - S.SWING_ATR_STOP * a:
        return "ATR trailing stop"
    return None


def swing(ctx):
    if not ctx.market_open or not ctx.due("swing", S.EOD_WINDOW):
        return
    peaks = ctx.state.setdefault("swing_peaks", {})
    mine = ctx.positions_of("swing")
    data = _daily_closes(ctx, S.SWING_UNIVERSE)
    market_up = spy_uptrend(ctx)
    for sym, pos in mine.items():
        if getattr(S, "SWING_SPY_EXIT", False) and not market_up:
            ctx.close("swing", sym, "SPY below its 200 day average")
            peaks.pop(sym, None)
            continue
        bars = data.get(sym, [])
        if len(bars) < 22:
            continue
        peaks[sym] = max(peaks.get(sym, float(pos["avg_entry_price"])), bars[-1]["c"])
        why = swing_exit(bars, peaks[sym])
        if why:
            ctx.close("swing", sym, why)
            peaks.pop(sym, None)
    for sym in list(peaks):
        if sym not in mine:
            peaks.pop(sym)
    if not ctx.paused and (not S.SWING_SPY_FILTER or market_up):
        slots = S.SWING_MAX_POSITIONS - len(ctx.positions_of("swing"))
        cands = []
        for sym in S.SWING_UNIVERSE:
            if sym in ctx.positions or ctx.has_open_order(sym) or sym in ctx.day_today:
                continue
            m = swing_entry(data.get(sym, []))
            if m is not None and getattr(S, "SWING_STOCK_TREND", False):
                closes = [b["c"] for b in data[sym]]
                s50, s200 = sma(closes, 50), sma(closes, 200)
                if not (s50 and s200 and s50 > s200):
                    m = None
            if m is not None:
                cands.append((m, sym, data[sym][-1]["c"]))
        cands.sort(reverse=True)
        for m, sym, price in cands[:max(slots, 0)]:
            slot = min(ctx.available("swing"), ctx.equity * S.ALLOC["swing"] / S.SWING_MAX_POSITIONS)
            qty = math.floor(slot / price)
            if qty >= 1 and ctx.buy("swing", sym, qty=qty, est_price=price,
                                    reason=f"{S.SWING_ENTRY_DAYS} day closing high, 3 month momentum {m:+.0%}"):
                peaks[sym] = price
    ctx.mark_done("swing")


# ======================================================================= crypto

def crypto_state(closes):
    """Replays the Turtle rule over the daily closes: 'in' or 'out' after the last close, None if too short."""
    n_in, n_out = S.CRYPTO_ENTRY_DAYS, S.CRYPTO_EXIT_DAYS
    if len(closes) < n_in + 1:
        return None
    state = "out"
    for i in range(n_in, len(closes)):
        c = closes[i]
        if state == "out" and c > max(closes[i - n_in:i]):
            state = "in"
        elif state == "in" and c < min(closes[max(0, i - n_out):i]):
            state = "out"
    return state


def daily_closes_utc(bars, now):
    """Last hourly close of each finished UTC day."""
    by_day = {}
    for b in bars:
        if b["t"] + timedelta(hours=1) <= now:
            by_day[b["t"].date()] = b["c"]
    today = now.date()
    return [c for d, c in sorted(by_day.items()) if d < today]


def crash_signal(hourly, now):
    """(drop, bar time) when the last finished hour closed CRASH_DROP or more below the close CRASH_HOURS earlier."""
    done = [b for b in hourly if b["t"] + timedelta(hours=1) <= now]
    if len(done) <= S.CRASH_HOURS:
        return None
    last = done[-1]
    if now - (last["t"] + timedelta(hours=1)) > timedelta(minutes=70):      # stale data: never act on it
        return None
    drop = last["c"] / done[-1 - S.CRASH_HOURS]["c"] - 1
    return (drop, last["t"]) if drop <= S.CRASH_DROP else None


def crypto(ctx):
    bars = ctx.api.crypto_bars(S.CRYPTO_UNIVERSE, "1Hour", ctx.now - timedelta(days=120))
    mine = ctx.positions_of("crypto")
    crash = ctx.state.setdefault("crypto_crash", {})            # symbol -> sell time (crash buys)
    last_sig = ctx.state.setdefault("crypto_crash_signal", {})   # symbol -> last signal bar time
    n = len(S.CRYPTO_UNIVERSE)
    for sym in S.CRYPTO_UNIVERSE:
        key = sym.replace("/", "")
        closes = daily_closes_utc(bars.get(sym, []), ctx.now)
        state = crypto_state(closes)
        if state is None:
            continue
        if key in crash:
            if key not in mine and not ctx.has_open_order(key):
                crash.pop(key)                                   # sold elsewhere
            elif ctx.now >= datetime.fromisoformat(crash[key]):
                crash.pop(key)
                if state != "in":
                    ctx.close("crypto", key, f"crash bounce: {S.CRASH_HOLD_HOURS} hours are up")
            continue
        slot = math.floor(min(ctx.available("crypto"), ctx.equity * S.ALLOC["crypto"] / n) * 100) / 100
        if key in mine and state == "out":
            ctx.close("crypto", key, f"closed below its {S.CRYPTO_EXIT_DAYS} day low")
        elif key not in mine and state == "in" and not ctx.paused and not ctx.has_open_order(key):
            if slot >= 10:
                ctx.buy("crypto", sym, notional=slot, est_price=closes[-1], time_in_force="gtc",
                        reason=f"in a {S.CRYPTO_ENTRY_DAYS} day breakout trend")
        elif key not in mine and not ctx.paused and not ctx.has_open_order(key):
            sig = crash_signal(bars.get(sym, []), ctx.now)
            prev = last_sig.get(key)
            if sig and (not prev or sig[1] - datetime.fromisoformat(prev) >= timedelta(hours=S.CRASH_HOLD_HOURS)):
                last_sig[key] = sig[1].isoformat()
                if slot >= 10 and ctx.buy("crypto", sym, notional=slot, est_price=bars[sym][-1]["c"],
                                          time_in_force="gtc", reason=f"crash: {sig[0]:.1%} in {S.CRASH_HOURS} hours"):
                    crash[key] = (ctx.now + timedelta(hours=S.CRASH_HOLD_HOURS)).isoformat()


# ======================================================================= options wheel

def pick_contract(snapshots, kind, target_delta, price, min_strike=None, today=None):
    """Choose the contract whose delta is closest to the target. Returns (symbol, bid, ask, strike, dte)."""
    best = None
    for sym, snap in snapshots.items():
        _, exp, k, strike = parse_occ(sym)
        if k != kind:
            continue
        if min_strike and strike < min_strike:
            continue
        q = snap.get("latestQuote") or {}
        bid, ask = q.get("bp") or 0, q.get("ap") or 0
        if bid < S.WHEEL_MIN_BID or ask <= 0:
            continue
        delta = (snap.get("greeks") or {}).get("delta")
        if delta is None:   # no greeks: approximate with distance from the price
            delta = max(0.0, 0.5 - abs(strike - price) / price * 5)
        if kind == "put" and strike > price:
            continue
        if kind == "call" and strike < price:
            continue
        dte = (date.fromisoformat(exp) - today).days
        score = abs(abs(delta) - target_delta) + abs(dte - 30) / 1000
        if best is None or score < best[0]:
            best = (score, sym, bid, ask, strike, dte)
    return best[1:] if best else None


def reprice_options(ctx, wait_min=45, step=0.10, max_tries=3):
    """Option sells start at the middle price and may never fill. After 45 minutes unfilled,
    lower the price 10%, up to 3 times a day (never under the minimum bid)."""
    tries = ctx.state.setdefault("wheel_reprice", {})
    if tries.get("date") != str(ctx.now_et.date()):
        tries.clear()
        tries["date"] = str(ctx.now_et.date())
    for o in list(ctx.orders):
        sym = o["symbol"]
        if len(sym) <= 15 or o.get("side") != "sell" or o.get("type") != "limit" or float(o.get("filled_qty") or 0):
            continue
        try:
            age = ctx.now - datetime.fromisoformat(o["created_at"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        limit = float(o.get("limit_price") or 0)
        new = round(limit * (1 - step), 2)
        if age < timedelta(minutes=wait_min) or tries.get(sym, 0) >= max_tries or new < S.WHEEL_MIN_BID:
            continue
        try:
            ctx.api.cancel_order(o["id"])
        except Exception:
            continue
        ctx.orders.remove(o)
        _, _, kind, strike = parse_occ(sym)
        tries[sym] = tries.get(sym, 0) + 1
        ctx.option_order("options", sym, "sell", int(float(o["qty"])), limit=new,
                         collateral=strike * 100 * int(float(o["qty"])) if kind == "put" else 0.0,
                         reason=f"unfilled for {int(age.total_seconds() // 60)} min, price lowered to {new}")


def wheel(ctx):
    if not ctx.market_open:
        return
    level = int(ctx.account.get("options_trading_level") or 0)
    opts = {s: p for s, p in ctx.positions.items() if p.get("asset_class") == "us_option"}
    # take profit on short options at 50% of the premium
    for sym, p in opts.items():
        qty = float(p["qty"])
        if qty < 0 and float(p.get("current_price") or 0) <= float(p["avg_entry_price"]) * (1 - S.WHEEL_TAKE_PROFIT):
            if not ctx.has_open_order(sym):
                ctx.option_order("options", sym, "buy", int(-qty),
                                 limit=round(max(float(p["current_price"]), 0.01) * 1.05 + 0.01, 2),
                                 reason="50% of premium earned, buying back")
    reprice_options(ctx)
    if ctx.paused or level < 1 or not ctx.due("options", S.WHEEL_WINDOW):
        return
    today = ctx.now_et.date()
    gte = str(today + timedelta(days=S.WHEEL_MIN_DTE))
    lte = str(today + timedelta(days=S.WHEEL_MAX_DTE))
    short_by_root = {}
    for sym, p in opts.items():
        root, _, kind, _ = parse_occ(sym)
        if float(p["qty"]) < 0:
            short_by_root.setdefault(root, []).append(kind)
    prices = ctx.api.latest_prices(S.WHEEL_UNIVERSE)

    # covered calls on assigned shares
    for sym, p in ctx.positions_of("options").items():
        if sym in opts:
            continue
        lots = int(float(p["qty"])) // 100
        if lots < 1 or "call" in short_by_root.get(sym, []) or ctx.has_open_order(sym):
            continue
        snaps = ctx.api.option_snapshots(sym, "call", gte, lte)
        pick = pick_contract(snaps, "call", S.WHEEL_CALL_DELTA, prices.get(sym, float(p["current_price"])),
                             min_strike=float(p["avg_entry_price"]), today=today)
        if pick:
            osym, bid, ask, strike, dte = pick
            ctx.option_order("options", osym, "sell", lots, limit=round((bid + ask) / 2, 2),
                             reason=f"covered call {strike} strike, {dte} days")

    # one new cash secured put per day, on the best paying affordable stock
    room = ctx.available("options")
    best = None
    for sym in S.WHEEL_UNIVERSE:
        price = prices.get(sym)
        if not price or price * 100 > room or sym in short_by_root or sym in ctx.positions or ctx.has_open_order(sym):
            continue
        snaps = ctx.api.option_snapshots(sym, "put", gte, lte)
        pick = pick_contract(snaps, "put", S.WHEEL_PUT_DELTA, price, today=today)
        if not pick:
            continue
        osym, bid, ask, strike, dte = pick
        if strike * 100 > room:
            continue
        mid = (bid + ask) / 2
        yearly = mid / strike * 365 / max(dte, 1)
        if best is None or yearly > best[0]:
            best = (yearly, osym, mid, strike, dte)
    if best:
        yearly, osym, mid, strike, dte = best
        ctx.option_order("options", osym, "sell", 1, limit=round(mid, 2), collateral=strike * 100,
                         reason=f"cash secured put {strike} strike, {dte} days, {yearly:.0%} a year")
    ctx.mark_done("options")


# day trading runs on the always-on server (server/daytrader.py); the old 5 minute version is kept but unused
def calm_should_hold(closes):
    """True when a calm-after-the-storm entry happened within the last CALM_HOLD_DAYS closes (today included)."""
    rets = [b / a - 1 for a, b in zip(closes[:-1], closes[1:])]

    def sd(x):
        m = sum(x) / len(x)
        return (sum((v - m) ** 2 for v in x) / (len(x) - 1)) ** 0.5

    n = len(rets)
    need = 252 + 20 + S.CALM_LOOKBACK + S.CALM_HOLD_DAYS + 2
    if n < need:
        return False
    v20 = {i: sd(rets[i - 19:i + 1]) for i in range(19, n)}
    v5 = {i: sd(rets[i - 4:i + 1]) for i in range(4, n)}

    def high_vol(i):
        past = sorted(v20[k] for k in range(i - 251, i + 1) if k in v20)
        if len(past) < 252:
            return False
        q = S.CALM_SPIKE_PCTL * (len(past) - 1)        # same interpolation as pandas quantile
        lo = int(q)
        thr = past[lo] + (past[min(lo + 1, len(past) - 1)] - past[lo]) * (q - lo)
        return v20[i] > thr

    hv = {i: high_vol(i) for i in range(n - S.CALM_HOLD_DAYS - S.CALM_LOOKBACK - 1, n)}

    def signal(i):
        storm = any(hv.get(k, False) for k in range(i - S.CALM_LOOKBACK + 1, i + 1))
        return storm and v5[i] < S.CALM_RATIO * v20[i]

    sig = {i: signal(i) for i in range(n - S.CALM_HOLD_DAYS - 1, n)}
    return any(sig[i] and not sig[i - 1] for i in range(n - S.CALM_HOLD_DAYS, n))


def pension_check(ctx, closes_spy, closes_tlt_by_day):
    """Hold SPY through month end when bonds beat stocks this month (funds must rebalance into stocks).
    Returns True while that hold is on. Decided once, with PENSION_DAYS_LEFT trading days left."""
    if not S.PENSION_ON:
        return False
    today = ctx.now_et.date()
    month = today.strftime("%Y-%m")
    p = ctx.state.setdefault("pension", {})
    month_end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    days = [d["date"] for d in ctx.api.calendar(today, month_end)]
    left = len([d for d in days if d > str(today)])
    if left == S.PENSION_DAYS_LEFT and p.get("checked") != month:
        p["checked"] = month
        first = today.replace(day=1)
        spy_prev = [c for d, c in closes_spy if d < first]
        tlt_prev = [c for d, c in closes_tlt_by_day if d < first]
        if spy_prev and tlt_prev:
            gap = (closes_spy[-1][1] / spy_prev[-1] - 1) - (closes_tlt_by_day[-1][1] / tlt_prev[-1] - 1)
            p["last_gap"] = round(gap, 4)
            if gap < -S.PENSION_GAP:
                p["month"] = month
    return p.get("month") == month and left >= 1


def calm(ctx):
    if not ctx.market_open or not ctx.due("calm", S.EOD_WINDOW):
        return
    sym = S.CALM_SYMBOL
    today = ctx.now_et.date()
    bars = ctx.api.history_bars([sym, "TLT"], "1Day", ctx.now - timedelta(days=600), ctx.now)
    last = ctx.api.latest_prices([sym, "TLT"])
    by_day = {}
    for s in (sym, "TLT"):
        rows = [(b["t"].astimezone(ctx.et).date(), b["c"]) for b in bars.get(s, []) if b["t"].astimezone(ctx.et).date() < today]
        if last.get(s):
            rows.append((today, last[s]))                # latest price stands in for today's close
        by_day[s] = rows
    closes = [c for _, c in by_day[sym]]
    if not last.get(sym) or len(closes) < 300:
        return
    storm = calm_should_hold(closes)
    pension = pension_check(ctx, by_day[sym], by_day["TLT"])
    price = closes[-1]
    share = max(S.PENSION_SHARE if pension else 0.0, S.CALM_SHARE if storm else 0.0)
    target = math.floor(min(ctx.equity * share, ctx.equity * S.ALLOC["calm"]) / price)
    mine = ctx.positions_of("calm")
    held = int(float(mine[sym]["qty"])) if sym in mine else 0
    why = "month end: funds must buy stocks back (bonds beat stocks)" if pension else "volatility storm has calmed down"
    if held and target == 0:
        ctx.close("calm", sym, "hold period over")
    elif held > target and target > 0 and held - target >= max(1, 0.2 * held):
        ctx.sell("calm", sym, held - target, "month end hold over, back to the smaller calm size")
    elif target > held and not ctx.paused and not ctx.has_open_order(sym):
        qty = min(target - held, math.floor(ctx.available("calm") / price))
        if qty >= 1 and (held == 0 or qty >= 0.2 * target):
            ctx.buy("calm", sym, qty=qty, est_price=price, reason=why)
    ctx.mark_done("calm")

def crisis_members(ctx):
    """Crisis assets whose last 126 trading day return beats T-bills."""
    syms = list(S.CRISIS_ASSETS) + [S.CRISIS_BENCH]
    bars = ctx.api.history_bars(syms, "1Day", ctx.now - timedelta(days=260), ctx.now)
    ret = {}
    for s in syms:
        c = [b["c"] for b in bars.get(s, [])]
        if len(c) > S.CRISIS_LOOKBACK:
            ret[s] = c[-1] / c[-1 - S.CRISIS_LOOKBACK] - 1
    bench = ret.get(S.CRISIS_BENCH, 0.0)
    return [s for s in S.CRISIS_ASSETS if s in ret and ret[s] > bench], ret


def sweep(ctx):
    """Idle cash: the crisis sleeve (rebalanced on the first sweep of each month) plus SGOV T-bills for the rest.
    Daily, SGOV takes up the changes in idle cash; runs last, near the close."""
    if not S.SWEEP_ON or not ctx.market_open or not ctx.due("sweep", S.SWEEP_WINDOW):
        return
    sym = S.SWEEP_SYMBOL
    keep = ctx.equity * (sum(S.ALLOC.get(k, 0) for k in S.SWEEP_KEEP_FOR) + S.SWEEP_BUFFER)
    gap = ctx.real_cash - keep                      # + means idle cash to put away, - means cash needed back
    assets = [sym] + (list(S.CRISIS_ASSETS) if S.CRISIS_ON else [])
    prices = ctx.api.latest_prices(assets)
    if not prices.get(sym):
        return
    held = {s: int(float(ctx.positions[s]["qty"])) for s in assets if s in ctx.positions}
    value = {s: held[s] * prices.get(s, 0) for s in held}
    month = ctx.now_et.strftime("%Y-%m")
    st = ctx.state.setdefault("crisis", {})

    if S.CRISIS_ON and st.get("month") != month and not ctx.paused:
        # monthly: split all the idle money (current sleeve + today's gap) between the trending crisis assets and SGOV
        total = max(0.0, sum(value.values()) + gap)
        members, rets = crisis_members(ctx)
        st.update({"month": month, "members": members, "returns": {k: round(v, 4) for k, v in rets.items()}})
        target = {s: (total / len(S.CRISIS_ASSETS) if s in members else 0.0) for s in S.CRISIS_ASSETS}
        for s in S.CRISIS_ASSETS:                      # sells first, so the buys have the cash
            px = prices.get(s)
            want = math.floor(target[s] / px) if px else 0
            if held.get(s, 0) > want:
                ctx.sell("sweep", s, held[s] - want, "crisis sleeve: monthly rebalance")
                gap += (held[s] - want) * px
        for s in S.CRISIS_ASSETS:
            px = prices.get(s)
            want = math.floor(target[s] / px) if px else 0
            if want > held.get(s, 0) and not ctx.has_open_order(s):
                qty = want - held.get(s, 0)
                ctx.buy("sweep", s, qty=qty, est_price=px, reason="crisis sleeve: trending up vs T-bills")
                gap -= qty * px
        # the rest of the idle money goes to SGOV
        want = math.floor(max(0.0, total - sum(target.values())) / prices[sym])
        h = held.get(sym, 0)
        if want > h:
            ctx.buy("sweep", sym, qty=want - h, est_price=prices[sym], reason="idle cash to T-bills")
        elif h > want:
            ctx.sell("sweep", sym, h - want, "T-bills to the crisis sleeve")
        ctx.mark_done("sweep")
        return

    # other days: SGOV absorbs the change, only when it is over 3% of the account
    if gap > ctx.equity * S.SWEEP_STEP and not ctx.paused and not ctx.has_open_order(sym):
        qty = math.floor(gap / prices[sym])
        if qty >= 1:
            ctx.buy("sweep", sym, qty=qty, est_price=prices[sym], reason=f"idle cash to T-bills (${qty * prices[sym]:,.0f})")
    elif gap < -ctx.equity * S.SWEEP_STEP:
        need = -gap
        for s in assets:                               # SGOV first, then the crisis assets
            if need <= 0 or not held.get(s) or not prices.get(s):
                continue
            qty = min(held[s], math.ceil(need / prices[s]))
            ctx.sell("sweep", s, qty, "back to cash: strategies need it")
            need -= qty * prices[s]
    ctx.mark_done("sweep")


ALL = [("daily", daily), ("swing", swing), ("calm", calm), ("crypto", crypto), ("options", wheel)]
