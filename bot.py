"""
One pass of the bot. GitHub Actions runs this every 5 minutes.

Env: ALPACA_KEY_ID, ALPACA_SECRET_KEY, LIVE ("true" for real money, anything else = paper),
     BOT_DATA_DIR (default data), ALERT_FILE (optional: errors are written here).
"""

import csv
import io
import json
import time
import math
import os
import sys
import traceback
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import settings as S
import fills_io
import health
import orders
import sheet_data
import strategies
from alpaca_api import Alpaca, AlpacaError
from server import own
from indicators import parse_occ

ET = ZoneInfo("America/New_York")
DATA = os.environ.get("BOT_DATA_DIR", "data")

# Fixed owners: symbols only one strategy ever trades. Daily and swing share a list, so
# for those the bot remembers who bought what (OWNED, saved in state.json).
OWNER = {}
for _name, _syms in (("crypto", S.CRYPTO_UNIVERSE), ("options", S.WHEEL_UNIVERSE), ("momo", ["QQQ", "PSQ"]),
                     ("calm", [S.CALM_SYMBOL]), ("overnight", list(S.OVERNIGHT_SYMBOLS)),
                     ("sweep", [S.SWEEP_SYMBOL] + list(S.CRISIS_ASSETS)), ("ibs", [S.IBS_BUY])):
    for _s in _syms:
        OWNER[_s.replace("/", "")] = _name
SHARED = {s: "daily" for s in S.DAILY_UNIVERSE}
SHARED.update({s: "day" for s in S.DAY_UNIVERSE if s not in SHARED})
OWNED = {}
DAY_SYMS = set()          # symbols with live orders from the server's day trader ("day-" order ids)
# client order id prefixes of the server programs: their shares and orders are never the bot's (DECISIONS #31)
SERVER_PREFIXES = ("day-", "momo-", "spym-", "overnight-", "ibs-", "gap-", "lunch-", "pmbo-", "trend-")


def norm(symbol):
    return symbol.replace("/", "")


def order_book():
    return fills_io.order_book(DATA)


def relabel_fills():
    """How many fills read with another strategy than the one written (from the order log, for example the 11 swing
    closes of 2026-12-04 written as daily). Read only: fills.csv is raw and never rewritten (A 1.x); every reader
    gets the corrected label through fills_io.load_fills."""
    return sum(r["strategy"] != r["strategy_recorded"] for r in fills_io.load_fills(DATA))


def read_pause_state(data):
    """True = paused (no new entries; exits still happen). Same rule as server/switch.py (A 2.2): not paused only
    when data/PAUSE_STATE says exactly "running". Missing, empty or anything else = paused. During the move from
    the old switch, data/PAUSED.flag still pauses too."""
    if os.path.exists(os.path.join(data, "PAUSED.flag")):
        return True
    try:
        with open(os.path.join(data, "PAUSE_STATE")) as f:
            return f.read().strip() != "running"
    except OSError:
        return True


def owner_of(symbol, asset_class=""):
    if asset_class == "us_option" or len(symbol) > 15 and symbol[-9] in "CP" and symbol[-8:].isdigit():
        return "options"
    s = norm(symbol)
    if s in DAY_SYMS:
        return "day"
    return OWNER.get(s) or OWNED.get(s) or SHARED.get(s, "manual")


def write_execution(ctx):
    """data/info_execution.csv: per strategy, last 7 days of orders by outcome (both programs, all orders in the
    account), and the money each strategy holds now against its set share."""
    since = ctx.now - timedelta(days=7)
    known = set(S.ALLOC) | {"sweep"}
    stats = {}
    orders = ctx.api.orders(status="all", after=since, nested=False)
    # stop loss legs and closing orders carry no strategy id: credit them to the strategy that traded the symbol that day
    book = order_book()
    by_day = {}
    for o in orders:
        cid = str(o.get("client_order_id", ""))
        if cid.split("-")[0] in known:
            by_day[(norm(o["symbol"]), str(o.get("created_at", ""))[:10])] = cid.split("-")[0]
    for o in orders:
        cid = str(o.get("client_order_id", ""))
        who = cid.split("-")[0] if cid.split("-")[0] in known else book.get(str(o.get("id", ""))) or \
            by_day.get((norm(o["symbol"]), str(o.get("created_at", ""))[:10])) or owner_of(o["symbol"], o.get("asset_class", ""))
        st = stats.setdefault(who, {"orders": 0, "filled": 0, "partially_filled": 0, "canceled": 0, "expired": 0,
                                    "rejected": 0, "open": 0})
        st["orders"] += 1
        status = o.get("status", "")
        if status in st:
            st[status] += 1
        elif status in ("new", "accepted", "pending_new", "held"):
            st["open"] += 1
    held = {}
    for s, p in ctx.positions.items():
        k = owner_of(s, p.get("asset_class", ""))
        held[k] = held.get(k, 0.0) + abs(float(p.get("market_value") or 0))
    with open(os.path.join(DATA, "info_execution.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Strategy", "Orders 7d", "Filled", "Part filled", "Cancelled", "Expired", "Rejected", "Open",
                    "Held now ($)", "Held now (% of account)", "Set share (%)"])
        for k in sorted(set(stats) | set(held) | {a for a, v in S.ALLOC.items() if v > 0}):
            st = stats.get(k, {})
            share = S.ALLOC.get(k, 0) * 100
            w.writerow([k, st.get("orders", 0), st.get("filled", 0), st.get("partially_filled", 0), st.get("canceled", 0),
                        st.get("expired", 0), st.get("rejected", 0), st.get("open", 0), round(held.get(k, 0.0)),
                        round(held.get(k, 0.0) / ctx.equity * 100, 1) if ctx.equity else 0, round(share, 1)])


def record_server_blocks(data, server_seen, now):
    """data/server_risk_blocks.csv: one row per New York day on which the server's risk gate logged orders
    (A 2.1b), with the highest count the heartbeat showed and when. A derived file, rewritten whole."""
    n = health.parse_rb(server_seen)
    if not n:
        return
    path = os.path.join(data, "server_risk_blocks.csv")
    day = str(now.astimezone(ET).date())
    rows = {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            rows = {r["date_et"]: r for r in csv.DictReader(f)}
    old = rows.get(day)
    if old and (int(old["rows"]) >= n or n < 0):
        return
    rows[day] = {"date_et": day, "rows": n, "seen_utc": now.strftime("%Y-%m-%d %H:%M")}
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["date_et", "rows", "seen_utc"], lineterminator="\n")
    w.writeheader()
    for k in sorted(rows):
        w.writerow(rows[k])
    write_atomic(path, buf.getvalue())


def write_atomic(path, text):
    """Writes a whole file so that a kill mid write (loop.sh uses timeout) leaves either the old or the new file,
    never half of one: write a temp file next to it, then rename it over the old one."""
    tmp = f"{path}.tmp{os.getpid()}"
    try:
        with open(tmp, "w", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def csv_text(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()


def save_state(path, state):
    write_atomic(path, json.dumps(state, indent=1, sort_keys=True))


def append_csv(name, header, rows):
    if not rows:
        return
    path = os.path.join(DATA, name)
    if os.path.exists(path):
        with open(path) as f:
            old = list(csv.reader(f))
        if old and old[0] != header:              # columns changed: rewrite old rows under the new header
            n_old = len(old[0])
            fixed = []
            for r in old[1:]:
                d = dict(zip(old[0], r[:n_old]))
                fixed.append([d.get(h, "") for h in header])
            write_atomic(path, csv_text([header] + fixed))
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


class Ctx:
    def __init__(self, api, now, state, paused):
        self.api, self.now, self.state, self.paused = api, now, state, paused
        self.et = ET
        self.now_et = now.astimezone(ET)
        self.account = api.account()
        self.equity = float(self.account["equity"])
        self.real_cash = max(float(self.account["cash"]), 0.0)
        self.market_open = bool(api.clock()["is_open"])
        self.positions = {norm(p["symbol"]): p for p in api.positions()}
        # what was held when the run started, before any close: the health check's loss numbers pair this with
        # fills.csv, which also stops at the start of the run (a close's fill is only recorded next run)
        self.start_positions = dict(self.positions)
        self.sweep_value = sum(float(self.positions[s]["market_value"]) for s in [S.SWEEP_SYMBOL] + list(S.CRISIS_ASSETS)
                               if s in self.positions)
        self.cash = self.real_cash + self.sweep_value      # money strategies may spend: cash + the T-bill fund
        self.orders = api.open_orders()
        self._day_today = None
        self._server = None       # (shares, order ids) of the server programs, read once a run when a close needs it
        DAY_SYMS.clear()
        DAY_SYMS.update(norm(o["symbol"]) for o in self.orders if str(o.get("client_order_id", "")).startswith("day-"))
        self.spent = defaultdict(float)
        self.cache = {}
        self.swept = defaultdict(int)     # {symbol: shares} of the T-bill fund and crisis sleeve sold this run for cash
        self.new_orders = []      # placed this run; their cost is in self.spent, not in used()
        self.log = []
        self.data_dir = DATA
        self.risk_started = time.monotonic()    # the risk gate's context for this run; main() clears it at the end

    # ------------------------------------------------------------ bookkeeping
    def positions_of(self, strategy):
        return {s: p for s, p in self.positions.items() if owner_of(s, p.get("asset_class", "")) == strategy}

    def has_open_order(self, symbol):
        symbol = norm(symbol)
        for o in self.orders + self.new_orders:
            s = norm(o["symbol"])
            if s == symbol or (owner_of(s, o.get("asset_class", "")) == "options" and len(s) > 15 and parse_occ(s)[0] == symbol):
                return True
        return False

    def used(self, strategy):
        total = 0.0
        for s, p in self.positions_of(strategy).items():
            if p.get("asset_class") == "us_option":
                _, _, kind, strike = parse_occ(s)
                if kind == "put" and float(p["qty"]) < 0:
                    total += strike * 100 * abs(float(p["qty"]))
            else:
                total += abs(float(p.get("market_value") or 0))
        for o in self.orders:
            s = norm(o["symbol"])
            if owner_of(s, o.get("asset_class", "")) != strategy:
                continue
            qty = float(o.get("qty") or 0)
            if o.get("asset_class") == "us_option" or len(s) > 15:
                _, _, kind, strike = parse_occ(s)
                if kind == "put" and o["side"] == "sell":
                    total += strike * 100 * qty
            elif o["side"] == "buy":
                total += float(o.get("notional") or 0) or qty * float(o.get("limit_price") or 0)
        return total + self.spent[strategy]

    def available(self, strategy):
        room = self.equity * S.ALLOC[strategy] - self.used(strategy)
        return max(0.0, min(room, self.cash))

    def due(self, name, window):
        (h1, m1), (h2, m2) = window
        t = self.now_et.time()
        in_window = (h1, m1) <= (t.hour, t.minute) <= (h2, m2)
        return in_window and self.state.get("last_" + name) != str(self.now_et.date())

    def mark_done(self, name):
        self.state["last_" + name] = str(self.now_et.date())

    def _record(self, strategy, symbol, action, qty, notional, limit, reason, order_id, status):
        self.log.append([self.now.strftime("%Y-%m-%d %H:%M:%S"), strategy, symbol, action, qty, notional,
                         limit, reason, order_id, status])
        print(f"[{strategy}] {action} {symbol} qty={qty} notional={notional} limit={limit}: {reason} -> {status}")

    def _cid(self, strategy, symbol, purpose=""):
        """One id per order of the run. `purpose` tells apart several orders of one strategy in one symbol in the same
        run (the sales that raise cash, one per purchase). No counter: the same order sent again gets the same id, so
        the broker refuses a double."""
        return f"{strategy}-{norm(symbol)}-{self.now:%Y%m%d%H%M%S}{'-' + purpose if purpose else ''}"[:48]

    # ------------------------------------------------------------ actions
    def buy(self, strategy, symbol, qty=None, notional=None, est_price=0.0, reason="", time_in_force="day", **extra):
        order = {"symbol": symbol, "side": "buy", "type": "market", "time_in_force": time_in_force,
                 "client_order_id": self._cid(strategy, symbol), **extra}
        if notional:
            order["notional"] = str(notional)
        else:
            order["qty"] = str(qty)
        cost = notional or qty * est_price
        keep = 0.0 if strategy in S.SWEEP_KEEP_FOR or strategy == "sweep" else \
            self.equity * (sum(S.ALLOC.get(k, 0) for k in S.SWEEP_KEEP_FOR))
        short = cost - (self.real_cash - keep)          # leave the server's money (day, momo, ibs...) in cash
        if short > 0 and self.sweep_value > 0:
            self.raise_cash(min(short, self.sweep_value), f"{strategy}-{norm(symbol)}")
        try:
            res = orders.submit(self, strategy, order, est_price=est_price)
        except Exception as e:
            self._record(strategy, symbol, "buy", qty, notional, "", reason, "", f"error: {e}")
            return False
        self.spent[strategy] += cost
        self.cash -= cost
        self.real_cash -= cost
        self.new_orders.append(res)
        OWNED[norm(symbol)] = strategy
        self._record(strategy, symbol, "buy", qty, notional, "", reason, res.get("id", ""), res.get("status", ""))
        return True

    def option_order(self, strategy, symbol, side, qty, limit, reason, collateral=0.0):
        order = {"symbol": symbol, "side": side, "type": "limit", "qty": str(qty), "limit_price": str(limit),
                 "time_in_force": "day", "client_order_id": self._cid(strategy, symbol)}
        try:
            res = orders.submit(self, strategy, order, collateral=collateral)
        except Exception as e:
            self._record(strategy, symbol, f"{side} option", qty, "", limit, reason, "", f"error: {e}")
            return False
        self.spent[strategy] += collateral
        self.cash -= collateral
        self.new_orders.append(res)
        self._record(strategy, symbol, f"{side} option", qty, "", limit, reason, res.get("id", ""), res.get("status", ""))
        return True

    @property
    def day_today(self):
        """Symbols the day trader traded today (any 'day-' order since midnight New York). Other strategies leave
        them alone until tomorrow: the day trader's 15:45 sell closes the whole position in those symbols."""
        if self._day_today is None:
            start = self.now_et.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                self._day_today = {norm(o["symbol"]) for o in self.api.orders(status="all", after=start)
                                   if str(o.get("client_order_id", "")).startswith("day-")}
            except Exception:
                self._day_today = set()
        return self._day_today

    def raise_cash(self, need, purpose):
        """Sell enough of the T-bill fund (then the crisis sleeve) for a purchase (market hours only).
        purpose: the purchase it pays for ("swing-PANW"); it goes in the sale's order id."""
        if not self.market_open:
            return
        left = need * 1.01
        for sym in [S.SWEEP_SYMBOL] + list(S.CRISIS_ASSETS):
            if left <= 0 or sym not in self.positions:
                continue
            px = float(self.positions[sym].get("current_price") or 0)
            held = int(float(self.positions[sym]["qty"])) - self.swept[sym]     # positions are from the run's start
            if px <= 0 or held < 1:
                continue
            qty = min(held, math.ceil(left / px))
            if self.sell("sweep", sym, qty, f"cash for a purchase (${need:,.0f})", purpose):
                self.swept[sym] += qty
                left -= qty * px
                self.sweep_value = max(0.0, self.sweep_value - qty * px)
        time.sleep(2)
        self.real_cash = max(float(self.api.account()["cash"]), 0.0)

    def sell(self, strategy, symbol, qty, reason, purpose=""):
        """Sell part of a position (market order)."""
        try:
            res = orders.submit(self, strategy, {"symbol": norm(symbol), "qty": str(qty), "side": "sell", "type": "market",
                                                 "time_in_force": "day",
                                                 "client_order_id": self._cid(strategy, symbol, purpose)})
        except Exception as e:
            self._record(strategy, symbol, "sell", qty, "", "", reason, "", f"error: {e}")
            return False
        self._record(strategy, symbol, "sell", qty, "", "", reason, res.get("id", ""), res.get("status", ""))
        return True

    def server_book(self):
        """What the server programs hold and which open orders are theirs, from their own orders (server/own.py):
        ({symbol: shares}, {order ids, legs included}). Raises when the order list cannot be read in full."""
        if self._server is None:
            book = own.all_orders(self.api, self.now - timedelta(days=own.LOOKBACK_DAYS))
            held = defaultdict(float)
            for prefix in SERVER_PREFIXES:
                for s, q in own.count(book, prefix, pending=False).items():   # what filled: its pending sells stay its own
                    held[norm(s)] += q
            ids = set()
            for o in book:
                if str(o.get("client_order_id", "")).startswith(SERVER_PREFIXES):
                    ids.add(o.get("id"))
                    ids.update(leg.get("id") for leg in o.get("legs") or [])
            self._server = (dict(held), ids)
        return self._server

    def close(self, strategy, symbol, reason):
        """Sell the strategy's position. The account is shared with the server programs (the day trader can hold
        the same stock as swing): their shares are never sold and their orders never cancelled (DECISIONS #31).
        When nothing of theirs is in the symbol, the whole position is closed as before."""
        symbol = norm(symbol)
        crypto_or_option = "/" in symbol or owner_of(symbol, self.positions.get(symbol, {}).get("asset_class", "")) in ("crypto", "options")
        server_qty, server_ids = 0.0, set()
        if not crypto_or_option:
            try:
                held, server_ids = self.server_book()
                server_qty = held.get(symbol, 0.0)
            except Exception as e:                   # cannot tell whose shares are whose: sell nothing this run
                self._record(strategy, symbol, "sell all", "", "", "", reason, "", f"skipped: server orders unreadable ({e})")
                return False
        for o in [o for o in self.orders if norm(o["symbol"]) == symbol]:
            if o.get("id") in server_ids or str(o.get("client_order_id", "")).startswith(SERVER_PREFIXES):
                continue                             # a server program's order (its stop loss, closing order...)
            try:
                self.api.cancel_order(o["id"])
            except Exception:
                pass
            self.orders.remove(o)
        if server_qty > 0 and symbol in self.positions:
            mine = int(float(self.positions[symbol]["qty"]) - server_qty + 1e-9)
            if mine < 1:
                self._record(strategy, symbol, "sell all", 0, "", "", reason, "",
                             f"skipped: the {server_qty:g} shares held are the server programs'")
                OWNED.pop(symbol, None)
                return False
            if not self.sell(strategy, symbol, mine, f"{reason} (its own {mine}; {server_qty:g} are the server's)"):
                return False
            self.positions[symbol] = dict(self.positions[symbol], qty=str(float(self.positions[symbol]["qty"]) - mine))
            OWNED.pop(symbol, None)
            return True
        try:
            res = orders.close(self, strategy, symbol)
        except Exception as e:
            self._record(strategy, symbol, "sell all", "", "", "", reason, "", f"error: {e}")
            return False
        self._record(strategy, symbol, "sell all", self.positions.get(symbol, {}).get("qty", ""), "", "", reason,
                     res.get("id", ""), res.get("status", ""))
        self.positions.pop(symbol, None)
        OWNED.pop(symbol, None)
        return True


ORDER_HEADER = ["time_utc", "strategy", "symbol", "action", "qty", "notional", "limit", "reason", "order_id", "status"]
FILL_HEADER = ["time_utc", "strategy", "symbol", "side", "qty", "price", "value", "order_id", "fill_id"]


def recorded_fill_ids():
    """Alpaca fill ids already in fills.csv. Rows written before 2026-12 A 1.1 have no id and are not matched."""
    return {r["fill_id"] for r in fills_io.load_fills(DATA) if r.get("fill_id")}
EQUITY_HEADER = ["time_utc", "equity", "cash"] + list(S.ALLOC)


def record_fills(api, state):
    fills = api.fills(after=state.get("last_fill_time"))
    seen = set(state.get("last_fill_ids", [])) | recorded_fill_ids()    # the file wins if state.json is behind
    book = order_book()
    rows = []
    for f in fills:
        if f["id"] in seen:
            continue
        qty, price = float(f["qty"]), float(f["price"])
        mult = 100 if owner_of(f["symbol"]) == "options" and len(norm(f["symbol"])) > 15 else 1
        who = owner_of(f["symbol"])
        sym = norm(f["symbol"])
        if who not in ("crypto", "options", "momo", "calm", "overnight", "ibs", "sweep") and f.get("order_id"):
            try:                       # the order id says which strategy placed it ("day-", "daily-", ...)
                cid = str(api.get_order(f["order_id"]).get("client_order_id", ""))
                if cid.split("-")[0] in S.ALLOC:
                    who = cid.split("-")[0]
                    if f["side"] == "buy":
                        OWNED[sym] = who           # remember the buyer: stop losses and closes have no prefix
                elif sym in OWNED:
                    who = OWNED[sym]               # a stop loss leg or a close: credit the buyer
            except Exception:
                pass
            # the bot's own order log wins: a close placed by swing has no prefix and its symbol has already
            # been forgotten (close() drops it from OWNED), so the guess above lands on the shared list ("daily")
            who = book.get(f["order_id"], who)
        rows.append([f["transaction_time"][:19].replace("T", " "), who, f["symbol"], f["side"],
                     qty, price, round(qty * price * mult, 2), f.get("order_id", ""), f["id"]])
    if fills:
        state["last_fill_time"] = fills[-1]["transaction_time"]
        state["last_fill_ids"] = [f["id"] for f in fills if f["transaction_time"] == fills[-1]["transaction_time"]]
    append_csv("fills.csv", FILL_HEADER, rows)


def main(now=None):
    os.makedirs(DATA, exist_ok=True)
    state_path = os.path.join(DATA, "state.json")
    state = {}
    if os.path.exists(state_path):
        try:
            with open(state_path) as f:
                state = json.load(f)
        except ValueError as e:
            # Never trade on a guessed state: no entries and no exits until a person restores the file from git
            # (docs/RUNBOOK.md, "Restore data"). Starting from {} would also record every fill again.
            msg = (f"data/state.json is unreadable ({e}); the bot did nothing this run, exits included. "
                   "Restore the last good copy from git (see docs/RUNBOOK.md).")
            print("ERROR:", msg)
            alert = os.environ.get("ALERT_FILE")
            if alert:
                with open(alert, "w") as f:
                    f.write(f"errors\n* {msg}\n")
            write_critical([msg])                 # the bot is stopped until a person restores the file
            return 1
    paused = read_pause_state(DATA)
    api = Alpaca(live=os.environ.get("LIVE", "").lower() == "true")
    now = now or datetime.now(timezone.utc)
    errors = []
    orders.RUN_ROWS.clear()

    if S.NO_LEVERAGE and not state.get("configured"):
        try:
            api.configure(max_margin_multiplier="1", no_shorting=True)
            state["configured"] = True
        except Exception as e:
            errors.append(f"account setup: {e}")

    OWNED.clear()
    OWNED.update(state.get("owned", {}))
    try:                                         # first, so sells are credited to whoever bought
        record_fills(api, state)
        save_state(state_path, state)           # at once: a failure later in the run must not re-record these fills
    except Exception as e:
        errors.append(f"fills: {e}")
    try:
        n = relabel_fills()
        if n:
            print(f"{n} fills read with the strategy from the order log (fills.csv itself is never rewritten)")
    except Exception as e:
        errors.append(f"relabel fills: {e}")
    try:
        ctx = Ctx(api, now, state, paused)
    except AlpacaError as e:
        if e.status in (401, 403):               # the account itself cannot be read: the keys are wrong or revoked
            write_critical([f"Alpaca refused the account 1 keys (HTTP {e.status}): the bot cannot trade. "
                            "Check the GitHub secrets (docs/RUNBOOK.md, rotate keys)."])
        raise
    for sym in list(OWNED):                      # forget positions that are gone (stopped out, sold elsewhere)
        if sym not in ctx.positions and not ctx.has_open_order(sym):
            OWNED.pop(sym)
    print(f"{now:%Y-%m-%d %H:%M} UTC  equity {ctx.equity:,.2f}  cash {ctx.cash:,.2f}  "
          f"market {'open' if ctx.market_open else 'closed'}{'  PAUSED' if paused else ''}")
    try:
        for name, fn in strategies.ALL:
            if S.ALLOC.get(name, 0) <= 0:
                continue
            try:
                fn(ctx)
            except Exception as e:
                traceback.print_exc()
                errors.append(f"{name}: {e}")
        try:
            strategies.sweep(ctx)                # last: parks whatever cash is left over
        except Exception as e:
            traceback.print_exc()
            errors.append(f"sweep: {e}")
    finally:
        ctx.risk_started = None                  # no order may use this run's risk context after the strategies

    append_csv("orders.csv", ORDER_HEADER, ctx.log)
    hour = now.strftime("%Y-%m-%d %H")
    if state.get("last_equity_hour") != hour:
        state["last_equity_hour"] = hour
        by = {k: round(sum(abs(float(p.get("market_value") or 0)) for p in ctx.positions_of(k).values()), 2)
              for k in S.ALLOC}
        append_csv("equity.csv", EQUITY_HEADER,
                   [[now.strftime("%Y-%m-%d %H:%M"), ctx.equity, float(ctx.account["cash"])] + [by[k] for k in S.ALLOC]])

    state["owned"] = dict(OWNED)
    state.setdefault("start_equity", 100000.0)      # the paper account's starting balance
    server_seen = ""
    try:
        pos = [dict(p, strategy=owner_of(p["symbol"], p.get("asset_class", ""))) for p in ctx.api.positions()]
        # No current price, market value or open profit in the committed file (DECISIONS #36): data/ is public and
        # Alpaca market data may not be redistributed. The sheet gets the full positions in memory instead.
        with open(os.path.join(DATA, "positions.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["symbol", "strategy", "qty", "avg_entry_price"])
            for p in pos:
                w.writerow([p["symbol"], p["strategy"], p["qty"], p["avg_entry_price"]])
        try:
            write_execution(ctx)
        except Exception as e:
            errors.append(f"execution report: {e}")
        with open(os.path.join(DATA, "open_orders.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["created_utc", "strategy", "symbol", "side", "type", "qty", "limit", "stop", "time_in_force", "status"])
            for o in ctx.api.open_orders(nested=False):
                w.writerow([str(o.get("created_at", ""))[:19], str(o.get("client_order_id", "")).split("-")[0], o["symbol"],
                            o["side"], o.get("type"), o.get("qty"), o.get("limit_price") or "", o.get("stop_price") or "",
                            o.get("time_in_force"), o.get("status")])
        try:
            for w in ctx.api.watchlists():
                if w["name"].startswith("server "):
                    server_seen = w["name"][len("server "):].replace(" UTC", "")
        except Exception:
            pass
        try:
            record_server_blocks(DATA, server_seen, now)
        except Exception as e:
            errors.append(f"server risk blocks: {e}")
        sheet_data.main(DATA, now.replace(tzinfo=None), float(state["start_equity"]), server_seen, ctx.equity, pos)
    except Exception as e:
        errors.append(f"sheet files: {e}")

    warnings, critical = [], []
    try:
        fresh = health.new_alerts_keyed(state, health.check(ctx, owner_of, os.path.join(DATA, "fills.csv"),
                                                            server_seen, float(state["start_equity"])))
        critical = [m for k, m in fresh if health.is_critical(k)]
        warnings = [m for k, m in fresh if not health.is_critical(k)]
    except Exception as e:
        errors.append(f"health check: {e}")
    critical += paused_entries(orders.RUN_ROWS)

    save_state(state_path, state)

    for e in errors:
        print("ERROR:", e)                    # also in the run log, even while an open issue holds new alerts back
    alert = os.environ.get("ALERT_FILE")
    if errors and alert:
        with open(alert, "w") as f:
            f.write("errors\n" + "\n".join(f"* {e}" for e in errors) + "\n")
    health_file = os.environ.get("HEALTH_FILE")
    if warnings and health_file:
        with open(health_file, "w") as f:
            f.write("Strategy check\n\n" + "\n".join(f"* {w}" for w in warnings) + "\n")
    for w in warnings:
        print("HEALTH:", w)
    write_critical(critical)
    return 0


def paused_entries(rows):
    """Pause not applied: the risk gate (log mode) saw a new entry go out while the pause was on."""
    hits = sorted({f"{s} {sym}" for s, sym, why in rows if any(w.startswith("paused") for w in why)})
    return [f"The pause is on but the bot sent new entries anyway: {', '.join(hits)} (data/risk_log.csv)."] if hits else []


def write_critical(lines):
    """Problems that need Joan now (CRITICAL_FILE): scripts/loop.sh opens an issue that mentions him."""
    path = os.environ.get("CRITICAL_FILE")
    for m in lines:
        print("CRITICAL:", m)
    if lines and path:
        with open(path, "a") as f:
            f.write("".join(f"* {m}\n" for m in lines))


if __name__ == "__main__":
    sys.exit(main())
