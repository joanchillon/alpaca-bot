"""Plain Python indicators. Each takes a list of numbers (oldest first)."""


def sma(xs, n):
    if len(xs) < n:
        return None
    return sum(xs[-n:]) / n


def ema_series(xs, n):
    if len(xs) < n:
        return []
    k = 2 / (n + 1)
    e = sum(xs[:n]) / n
    out = [e]
    for x in xs[n:]:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def ema(xs, n):
    s = ema_series(xs, n)
    return s[-1] if s else None


def rsi(xs, n=2):
    """Wilder's RSI."""
    if len(xs) < n + 1:
        return None
    gains = losses = 0.0
    for a, b in zip(xs[:n], xs[1:n + 1]):
        d = b - a
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for a, b in zip(xs[n:-1], xs[n + 1:]):
        d = b - a
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def atr(bars, n=14):
    if len(bars) < n + 1:
        return None
    trs = []
    for prev, b in zip(bars[:-1], bars[1:]):
        trs.append(max(b["h"] - b["l"], abs(b["h"] - prev["c"]), abs(b["l"] - prev["c"])))
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


def parse_occ(symbol):
    """'F250117P00012000' -> ('F', '2025-01-17', 'put', 12.0)"""
    tail = symbol[-15:]
    root = symbol[:-15]
    exp = f"20{tail[0:2]}-{tail[2:4]}-{tail[4:6]}"
    kind = "put" if tail[6] == "P" else "call"
    return root, exp, kind, int(tail[7:]) / 1000
