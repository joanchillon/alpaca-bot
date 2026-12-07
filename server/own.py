"""What a server program itself holds in an account it shares with other strategies (DECISIONS #30).

The account is shared: the bot's swing book, calm or sweep can hold the same stock or fund as a server program
(SPY, SH, QQQ...). A program that reads "the position in SPY" as its own would sell the others' shares, as the day
trader did with PANW on Dec 3 (#29). So each program counts its own shares from its own orders, named by its
client_order_id prefix ("momo-", "overnight-", ...): what its buys filled minus what its sells sold. A market or
closing sell that can still fill counts in full, so a retry never sells twice; a stop loss or limit waiting counts what
filled. It sells only those shares, with its own tagged order, and never closes a whole position. The bot uses the
same count to leave the server programs' shares and orders alone (#31).
"""

from datetime import datetime, timedelta, timezone

PAGE = 500                # orders per page
LOOKBACK_DAYS = 10        # longest a server program holds: overnight, over a long weekend
DONE = ("canceled", "expired", "rejected")
RESTING = ("stop", "stop_limit", "trailing_stop", "limit")   # a stop loss waiting is not a sale: count what filled


class OrdersIncomplete(RuntimeError):
    """The order list could not be read in full: counting from it could overcount, so sell nothing."""


def all_orders(api, after):
    """Every order of the account since `after`, oldest first, following the pages: a cut list would miss the
    newest orders (the program's own sells). Each next page starts 1 s before the last order seen (Alpaca's `after`
    is exclusive, to the second) and repeats are dropped by id; a full page with nothing new raises."""
    out, seen = [], set()
    while True:
        raw = api.orders(status="all", after=after, nested=True, limit=PAGE)
        page = [o for o in raw if o.get("id") not in seen]
        out += page
        seen |= {o.get("id") for o in page}
        if len(raw) < PAGE:
            return out
        if not page or not raw[-1].get("submitted_at"):
            raise OrdersIncomplete(f"more than {PAGE} orders in one second, or no time to page on")
        after = datetime.fromisoformat(str(raw[-1]["submitted_at"]).replace("Z", "+00:00")) - timedelta(seconds=1)


def held(api, prefix, now=None, days=LOOKBACK_DAYS):
    """{symbol: shares} the program with client_order_id prefix `prefix` (e.g. "momo-") holds now. Raises
    OrdersIncomplete when the order list cannot be read in full."""
    now = now or datetime.now(timezone.utc)
    return count(all_orders(api, now - timedelta(days=days)), prefix)


def count(orders, prefix, pending=True):
    """{symbol: shares} from an order list (legs inside their parents) for the orders whose client id starts with
    `prefix`, and their legs. pending=True (the program itself): a market or closing sell on its way out counts in
    full, so it never sells twice. pending=False (the bot, about another program's shares): only what filled, so
    shares that program is still selling stay its own until they go."""
    flat = []
    for o in orders:
        if str(o.get("client_order_id", "")).startswith(prefix):
            flat.append(o)
            flat.extend(o.get("legs") or [])
    out = {}
    for o in flat:
        q = float(o.get("filled_qty") or 0)
        if pending and o.get("side") == "sell" and o.get("status") not in DONE and o.get("type") not in RESTING:
            q = max(q, float(o.get("qty") or 0))      # a market or closing sell on its way out
        out[o["symbol"]] = out.get(o["symbol"], 0.0) + (q if o.get("side") == "buy" else -q)
    return {s: q for s, q in out.items() if q > 1e-9}


_noted = set()


def note_unowned(positions, symbols, mine, prefix, now=None):
    """Logs once a day each of the program's symbols held in the account with none of it its own: shares it will
    never sell (another strategy's, or its own bought more than LOOKBACK_DAYS ago). Returns those symbols."""
    day = (now or datetime.now(timezone.utc)).date()
    out = sorted(p["symbol"] for p in positions if p["symbol"] in symbols and float(p.get("qty") or 0) > 0
                 and not mine.get(p["symbol"]))
    for s in out:
        if (prefix, s, day) not in _noted:
            _noted.add((prefix, s, day))
            print(f"[own] {prefix}: {s} is held in the account but none of it is this program's; left alone", flush=True)
    return out


def sellable(api, symbol, qty):
    """Whole shares of `qty` the account can sell now (never more than it holds)."""
    have = sum(float(p.get("qty") or 0) for p in api.positions() if p["symbol"] == symbol)
    return int(min(qty, have) + 1e-9)
