"""
Health checks for the paper test (started 2026-12-02). Run at the end of every GitHub bot run.
Each problem is reported once (remembered in state.json), as a GitHub issue. Only the critical ones (CRITICAL) mention Joan, so only
those are emailed to him.
Nothing here stops trading: on paper every strategy keeps going so we collect the data.

A strategy is flagged as failing when:
  - it has lost more than half of its backtest worst drop on its own money
  - it holds something it should not (overnight buys not sold after the open, day trading or
    QQQ momentum positions held after the close, crash buys held well past 48 hours)
  - its orders are rejected or error out
  - the Oracle server stops checking in during market hours, or reports errors
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone

import fills_io
import settings as S

TEST_START = "2026-12-02"
# half of each strategy's backtest worst drop, as a share of its money
LOSS_LIMIT = {"daily": 0.06, "swing": 0.10, "calm": 0.10, "crypto": 0.20, "options": 0.12,
              "momo": 0.06, "overnight": 0.08, "day": 0.05, "ibs": 0.13}
SERVER_SILENT_MIN = 30


def money_of(strategy):
    if strategy == "overnight":
        return sum(S.ALLOC.get(k, 0) for k in S.OVERNIGHT_FUNDED_BY)
    return S.ALLOC.get(strategy, 0)


def strategy_pl(fills_path, positions_by_strategy):
    """Profit so far per strategy: cash in from sells minus cash out for buys, plus what is still held."""
    flow = defaultdict(float)
    for r in fills_io.load_fills_file(fills_path):
        if r["time_utc"][:10] < TEST_START:
            continue
        v = float(r["value"] or 0)
        flow[r["strategy"]] += v if r["side"] in ("sell", "sell_short") else -v   # sell_short: options sold to open
    for k, mv in positions_by_strategy.items():
        flow[k] += mv
    return dict(flow)


def parse_seen(seen):
    """'2026-12-02 19:13 v9d4ffbd ERR momo' -> (datetime UTC, [parts with errors])."""
    parts = (seen or "").split()
    if len(parts) < 2:
        return None, []
    try:
        t = datetime.strptime(parts[0] + " " + parts[1], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        return None, []
    errs = parts[parts.index("ERR") + 1].split(",") if "ERR" in parts and parts.index("ERR") + 1 < len(parts) else []
    return t, errs


def parse_rb(seen):
    """'2026-12-07 15:10 v1a2b3c4 RB2 ERR momo' -> 2: rows the server's risk gate logged today (0 if none)."""
    for p in (seen or "").split():
        if p.startswith("RB") and p[2:].lstrip("-").isdigit():
            return int(p[2:])
    return 0


def check(ctx, owner_of, fills_path, server_seen, start_equity=100000.0):
    """Returns a list of (key, message). Keys say what was reported, so each problem is reported once."""
    out = []
    now, now_et = ctx.now, ctx.now_et
    today = str(now_et.date())

    # 1. losses beyond half the backtest's worst drop
    held = defaultdict(float)
    # positions as they were at the start of the run, to match fills.csv (which has no fills from this run yet);
    # the current positions would count a position closed this run as a total loss until its fill is recorded
    for s, p in getattr(ctx, "start_positions", ctx.positions).items():
        held[owner_of(s, p.get("asset_class", ""))] += float(p.get("market_value") or 0)
    for k, pl in strategy_pl(fills_path, held).items():
        if k not in LOSS_LIMIT:
            continue
        base = start_equity * money_of(k)
        if base > 0 and pl < -LOSS_LIMIT[k] * base:
            out.append((f"loss-{k}-{today}", f"{k} has lost ${-pl:,.0f} ({-pl / base:.1%} of its money), more than half of "
                                     f"its backtest worst drop. Paper test: it keeps trading; review before going live."))

    # 2. positions that should not be there
    t = now_et.hour * 60 + now_et.minute
    for s, p in ctx.positions.items():
        who = owner_of(s, p.get("asset_class", ""))
        if who == "overnight" and ctx.market_open and t >= 10 * 60:
            out.append((f"stuck-{s}-{today}", f"overnight: still holding {s} after the open (the morning sell failed)."))
        if who in ("momo", "day") and not ctx.market_open and now_et.weekday() < 5 and t >= 16 * 60 + 15:
            out.append((f"stuck-{s}-{today}", f"{who}: {s} is still held after the close; day trades must end flat."))
    for s, until in (ctx.state.get("crypto_crash") or {}).items():
        if now > datetime.fromisoformat(until) + timedelta(hours=3) and s in ctx.positions:
            out.append((f"stuck-{s}-crash-{until}", f"crypto: crash buy of {s} still held 3+ hours past its 48 hour exit."))

    # 2b. positions no strategy claims
    for s, p in ctx.positions.items():
        if owner_of(s, p.get("asset_class", "")) == "manual":
            out.append((f"owner-{s}-{today}", f"{s} is held but no strategy owns it (bought by hand, or bookkeeping lost)."))

    # 2c. options: every short call covered, short puts backed by cash, assignments and expiries reported
    try:
        from indicators import parse_occ
        shares = {s: float(p.get("qty") or 0) for s, p in ctx.positions.items() if len(s) <= 15}
        need = 0.0
        for s, p in ctx.positions.items():
            if len(s) <= 15:
                continue
            root, exp, kind, strike = parse_occ(s)
            q = float(p.get("qty") or 0)
            if q < 0 and kind == "call" and shares.get(root, 0) < 100 * -q:
                out.append((f"uncovered-{s}-{today}", f"options: short call {s} is not covered by {int(100 * -q)} {root} shares."))
            if q < 0 and kind == "put":
                need += strike * 100 * -q
        cash_like = getattr(ctx, "real_cash", 0.0) + getattr(ctx, "sweep_value", 0.0)
        if need and cash_like < need:
            out.append((f"collateral-{today}", f"options: short puts need ${need:,.0f} set aside, only ${cash_like:,.0f} in cash and T-bills."))
        for e in (ctx.api.option_events(now - timedelta(days=3)) if getattr(ctx, "api", None) else []):
            what = {"OPASN": "assigned", "OPEXC": "exercised", "OPEXP": "expired"}.get(e.get("activity_type"), e.get("activity_type"))
            out.append((f"optevent-{e.get('id')}", f"options: {e.get('symbol')} {what} on {str(e.get('date', ''))[:10]} "
                                                    f"(qty {e.get('qty')}). Check the wheel picked it up."))
    except Exception as ex:
        out.append((f"optcheck-error-{today}", f"options check could not run: {str(ex)[:150]}"))

    # 3. rejected or failed orders this run
    for row in ctx.log:
        status = str(row[-1])
        if status.startswith("error") or status in ("rejected", "canceled_by_broker"):
            out.append((f"order-{row[0]}-{row[2]}", f"{row[1]}: order for {row[2]} failed ({status[:160]})."))

    try:
        for o in ctx.api.orders(status="closed", after=now - timedelta(minutes=20), nested=False):
            if o.get("status") == "rejected":
                who = str(o.get("client_order_id", "")).split("-")[0]
                out.append((f"rejected-{o['id']}", f"{who}: {o['side']} order for {o['symbol']} was rejected by Alpaca."))
    except Exception:
        pass

    # 4. the Oracle server
    seen, errs = parse_seen(server_seen)
    if ctx.market_open and (seen is None or now - seen > timedelta(minutes=SERVER_SILENT_MIN)):
        out.append((f"server-silent-{today}", f"The Oracle server has not checked in since {server_seen or 'ever'}: "
                                              "day trading, QQQ momentum and overnight are not running."))
    for e in errs:
        out.append((f"server-err-{e}-{today}", f"The Oracle server reports errors in {e} today."))
    rb = parse_rb(server_seen)
    if rb > 0:
        out.append((f"server-rb-{today}", f"The Oracle server's risk gate (log mode, nothing was stopped) logged {rb} "
                                          "order(s) today it would have blocked: logs/risk_log_server.csv on the server."))
    elif rb < 0:
        out.append((f"server-rb-unreadable-{today}", "The Oracle server could not read its risk gate log today."))
    flags = set((server_seen or "").split())                  # lease, A 2.3 log mode: nothing was blocked
    if "L!" in flags:
        out.append((f"lease-other-{today}", "The Oracle server is not the holder named in data/LEASE (log mode, "
                                            "nothing was stopped): RUNBOOK section 5, rebuild or copy check."))
    if "D!" in flags:
        out.append((f"dup-server-{today}", "Two copies of the Oracle server program seem to run on account 1 (log "
                                           "mode, nothing was stopped): RUNBOOK section 5, two copies."))
    return out


# Problems that need Joan now: their issue mentions him (GitHub emails him only for mentions). The rest, no mention.
# server-silent: the server is not running; lease-other / dup-server: a second copy may trade (A 2.3).
CRITICAL = ("server-silent-", "lease-other-", "dup-server-")


def is_critical(key):
    return key.startswith(CRITICAL)


def new_alerts_keyed(state, found):
    """Like new_alerts, but (key, message) pairs, so the caller can split the critical ones."""
    seen = state.setdefault("health_alerted", {})
    fresh = [(k, m) for k, m in found if k not in seen]
    for k, _ in fresh:
        seen[k] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    if len(seen) > 300:                                   # keep the memory small
        for k in sorted(seen, key=seen.get)[:-200]:
            seen.pop(k)
    return fresh


def new_alerts(state, found):
    return [m for _, m in new_alerts_keyed(state, found)]
