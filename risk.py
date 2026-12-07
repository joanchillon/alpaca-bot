"""The risk gate's rules (A 2.1). Pure: no network, no files, no clock. orders.py calls it for every order.

Same limits as the code already applies, no new numbers (new loss limits are A 2.5, Joan's decision after Dec 16).
Orders that only reduce a position (a sell up to what is held, buying back a sold option, close_position) are
exempt: the gate must never stop an exit.
"""

import settings as S

MAX_CONTEXT_AGE = 300           # seconds; an older (or missing) context lets nothing new out once enforcing
CASH_SLACK = 1.01               # est_price vs the fill: the same 1% the cash raise already allows for


def is_option(symbol):
    return len(symbol) > 15 and symbol[-9] in "CP" and symbol[-8:].isdigit()


def cost_of(order, est_price=0.0, collateral=0.0):
    """One formula for what an order ties up: notional, else qty x estimated price; options: the collateral of a
    sold put, else qty x limit x 100. Same numbers Ctx.buy / Ctx.option_order already book."""
    if is_option(order["symbol"]):
        if collateral:
            return float(collateral)
        return float(order.get("qty") or 0) * float(order.get("limit_price") or 0) * 100
    if order.get("notional"):
        return float(order["notional"])
    return float(order.get("qty") or 0) * float(est_price or 0)


def reduces(order, held_qty):
    """True when the order can only make a position smaller: a sell up to the long quantity held, or a buy up to
    a short (sold option) quantity held."""
    qty = float(order.get("qty") or 0)
    if order["side"] == "sell":
        return held_qty > 0 and 0 < qty <= held_qty + 1e-9
    if order["side"] == "buy":
        return held_qty < 0 and 0 < qty <= -held_qty + 1e-9
    return False


def cap_share(strategy):
    """Share of equity one strategy may tie up: its ALLOC; the sweep may park all idle cash; overnight borrows the
    money of the day trading strategies it is funded by (settings.OVERNIGHT_FUNDED_BY)."""
    if strategy == "sweep":
        return 1.0
    if strategy == "overnight":
        return sum(S.ALLOC.get(k, 0.0) for k in getattr(S, "OVERNIGHT_FUNDED_BY", ()))
    return S.ALLOC.get(strategy, 0.0)


def reasons(order, ctx, strategy, cost, held_qty):
    """Why the order would be blocked ([] = allowed). ctx: dict with equity, cash_left (money strategies may still
    spend this run), paused, live, age (seconds, None = no context)."""
    if reduces(order, held_qty):
        return []
    out = []
    if ctx is None or ctx.get("age") is None or ctx["age"] > MAX_CONTEXT_AGE:
        return ["no fresh risk context"]
    if ctx.get("live"):
        out.append("LIVE is on: paper only until Joan decides otherwise")
    if ctx.get("paused"):
        out.append("paused: no new entries")
    if order["side"] == "sell" and not is_option(order["symbol"]):
        out.append(f"would open a short ({order.get('qty')} to sell, {held_qty:g} held): no stock shorts (the inverse funds are bought)")
    if cost > ctx["cash_left"] * CASH_SLACK + 0.01:
        out.append(f"cost {cost:,.2f} over the cash left this run {ctx['cash_left']:,.2f}")
    cap = ctx["equity"] * cap_share(strategy)
    if cost > cap * CASH_SLACK + 0.01:
        out.append(f"cost {cost:,.2f} over the {strategy} cap {cap:,.2f}")
    return out
