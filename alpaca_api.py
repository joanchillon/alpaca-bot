"""Small Alpaca REST client (trading + market data), no SDK needed."""

import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

PAPER = "https://paper-api.alpaca.markets"
LIVE = "https://api.alpaca.markets"
DATA = "https://data.alpaca.markets"


class AlpacaError(Exception):
    def __init__(self, status, body):
        super().__init__(f"Alpaca HTTP {status}: {body}")
        self.status = status
        self.body = body


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_ms(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def _bars(raw):
    return [{"t": parse_time(b["t"]), "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"]}
            for b in raw or []]


class Alpaca:
    def __init__(self, key=None, secret=None, live=False, feed="iex"):
        self.base = LIVE if live else PAPER
        self.feed = feed
        self.s = requests.Session()
        key = key or os.environ.get("ALPACA_KEY_ID")
        secret = secret or os.environ.get("ALPACA_SECRET_KEY")
        if key and secret:          # crypto market data works without keys
            self.s.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def _req(self, method, url, **kw):
        r = None
        for attempt in range(4):
            try:
                r = self.s.request(method, url, timeout=30, **kw)
            except (requests.ConnectionError, requests.Timeout):
                if method != "GET" or attempt == 3:      # an order may have gone through: don't send it twice
                    raise
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 429 or (r.status_code >= 500 and method == "GET"):
                try:
                    wait = float(r.headers.get("Retry-After", ""))
                except ValueError:
                    wait = 2 * (attempt + 1)
                time.sleep(min(max(wait, 1), 30))
                continue
            break
        if r.status_code >= 400:
            raise AlpacaError(r.status_code, r.text[:400])
        return r.json() if r.text else {}

    # ------------------------------------------------------------ trading
    def account(self):
        return self._req("GET", f"{self.base}/v2/account")

    def configure(self, **cfg):
        return self._req("PATCH", f"{self.base}/v2/account/configurations", json=cfg)

    def clock(self):
        return self._req("GET", f"{self.base}/v2/clock")

    def calendar(self, start, end):
        """Trading days between two dates (inclusive), as a list of {date, open, close}."""
        return self._req("GET", f"{self.base}/v2/calendar", params={"start": str(start), "end": str(end)})

    def option_events(self, after):
        """Option assignments, exercises and expiries since `after` (account activities)."""
        return self._req("GET", f"{self.base}/v2/account/activities",
                         params={"activity_types": "OPASN,OPEXC,OPEXP", "after": iso(after), "direction": "asc"})

    def portfolio_history(self, period="1M", timeframe="1D"):
        """The account's own equity history: {timestamp: [...], equity: [...], profit_loss: [...], ...}."""
        return self._req("GET", f"{self.base}/v2/account/portfolio/history",
                         params={"period": period, "timeframe": timeframe})

    def positions(self):
        return self._req("GET", f"{self.base}/v2/positions")

    def open_orders(self, nested=True):
        return self._req("GET", f"{self.base}/v2/orders",
                         params={"status": "open", "limit": 500, "nested": "true" if nested else "false"})

    def orders(self, status="all", after=None, limit=500, nested=True):
        params = {"status": status, "limit": limit, "nested": "true" if nested else "false", "direction": "asc"}
        if after:
            params["after"] = iso(after)
        return self._req("GET", f"{self.base}/v2/orders", params=params)

    def get_order(self, order_id):
        return self._req("GET", f"{self.base}/v2/orders/{order_id}")

    def watchlists(self):
        return self._req("GET", f"{self.base}/v2/watchlists")

    def heartbeat(self, name):
        """Store a short status in a watchlist name (the only free-text slot the account has)."""
        for w in self.watchlists():
            if w["name"].startswith("server "):
                return self._req("PUT", f"{self.base}/v2/watchlists/{w['id']}", json={"name": name, "symbols": []})
        return self._req("POST", f"{self.base}/v2/watchlists", json={"name": name, "symbols": []})

    def submit_order(self, **order):
        return self._req("POST", f"{self.base}/v2/orders", json=order)

    def cancel_order(self, order_id):
        return self._req("DELETE", f"{self.base}/v2/orders/{order_id}")

    def close_position(self, symbol):
        return self._req("DELETE", f"{self.base}/v2/positions/{quote(symbol.replace('/', ''), safe='')}")

    def fills(self, after=None):
        out, token = [], None
        while True:
            params = {"direction": "asc", "page_size": 100}
            if after:
                params["after"] = after
            if token:
                params["page_token"] = token
            page = self._req("GET", f"{self.base}/v2/account/activities/FILL", params=params)
            if not page:
                return out
            out += page
            if len(page) < 100:
                return out
            token = page[-1]["id"]

    def option_contracts(self, underlying, kind, exp_gte, exp_lte):
        out, token = [], None
        while True:
            params = {"underlying_symbols": underlying, "type": kind, "status": "active",
                      "expiration_date_gte": exp_gte, "expiration_date_lte": exp_lte, "limit": 1000}
            if token:
                params["page_token"] = token
            page = self._req("GET", f"{self.base}/v2/options/contracts", params=params)
            out += page.get("option_contracts") or []
            token = page.get("next_page_token")
            if not token:
                return out

    # ------------------------------------------------------------ market data
    def _paged_bars(self, url, params):
        out, token = {}, None
        while True:
            p = dict(params)
            if token:
                p["page_token"] = token
            page = self._req("GET", url, params=p)
            for sym, raw in (page.get("bars") or {}).items():
                out.setdefault(sym, []).extend(_bars(raw))
            token = page.get("next_page_token")
            if not token:
                return out

    def stock_bars(self, symbols, timeframe, start, end=None, feed=None):
        params = {"symbols": ",".join(symbols), "timeframe": timeframe, "start": iso(start),
                  "limit": 10000, "feed": feed or self.feed, "adjustment": "all"}
        if end:
            params["end"] = iso(end)
        return self._paged_bars(f"{DATA}/v2/stocks/bars", params)

    def history_bars(self, symbols, timeframe, start, now):
        """Bars from the full market (SIP) up to 16 minutes ago; the free plan allows that. Falls back to IEX."""
        try:
            return self.stock_bars(symbols, timeframe, start, now - timedelta(minutes=16), feed="sip")
        except AlpacaError:
            return self.stock_bars(symbols, timeframe, start, now - timedelta(minutes=16))

    def latest_prices(self, symbols):
        page = self._req("GET", f"{DATA}/v2/stocks/trades/latest",
                         params={"symbols": ",".join(symbols), "feed": self.feed})
        trades = page.get("trades") or {}
        # remembered for the decision log (A 2.1s): how old the price a program sized with was
        self.last_trades = {**getattr(self, "last_trades", {}), **{s: (t["p"], t.get("t")) for s, t in trades.items()}}
        return {s: t["p"] for s, t in trades.items()}

    def quote_before(self, symbol, crypto, t, window_s=5, feed="sip"):
        """The last quote at or before t, within window_s seconds (A 2.1s). Never a later one: that would be
        look-ahead. None when there is none. Stocks: feed "sip" (the national best bid/offer; the free plan allows
        it for times older than 15 minutes) or "iex". Crypto: Alpaca's own crypto book (feed is ignored)."""
        params = {"symbols": symbol, "start": iso_ms(t - timedelta(seconds=window_s)), "end": iso_ms(t),
                  "limit": 1, "sort": "desc"}
        if crypto:
            url = f"{DATA}/v1beta3/crypto/us/quotes"
        else:
            url, params["feed"] = f"{DATA}/v2/stocks/quotes", feed
        page = self._req("GET", url, params=params)
        quotes = [q for q in (page.get("quotes") or {}).get(symbol) or [] if parse_time(q["t"]) <= t]
        return max(quotes, key=lambda q: parse_time(q["t"])) if quotes else None

    def quote_before(self, symbol, crypto, t, window_s=5, feed="sip"):
        """The last quote at or before t, within window_s seconds (A 2.1s). Never a later one: that would be
        look-ahead. None when there is none. Stocks: feed "sip" (the national best bid/offer; the free plan allows
        it for times older than 15 minutes) or "iex". Crypto: Alpaca's own crypto book (feed is ignored)."""
        params = {"symbols": symbol, "start": iso_ms(t - timedelta(seconds=window_s)), "end": iso_ms(t),
                  "limit": 1, "sort": "desc"}
        if crypto:
            url = f"{DATA}/v1beta3/crypto/us/quotes"
        else:
            url, params["feed"] = f"{DATA}/v2/stocks/quotes", feed
        page = self._req("GET", url, params=params)
        quotes = [q for q in (page.get("quotes") or {}).get(symbol) or [] if parse_time(q["t"]) <= t]
        return max(quotes, key=lambda q: parse_time(q["t"])) if quotes else None

    def crypto_bars(self, symbols, timeframe, start):
        params = {"symbols": ",".join(symbols), "timeframe": timeframe, "start": iso(start), "limit": 10000}
        return self._paged_bars(f"{DATA}/v1beta3/crypto/us/bars", params)

    def option_snapshots(self, underlying, kind, exp_gte, exp_lte):
        out, token = {}, None
        while True:
            params = {"feed": "indicative", "type": kind, "expiration_date_gte": exp_gte,
                      "expiration_date_lte": exp_lte, "limit": 1000}
            if token:
                params["page_token"] = token
            page = self._req("GET", f"{DATA}/v1beta1/options/snapshots/{underlying}", params=params)
            out.update(page.get("snapshots") or {})
            token = page.get("next_page_token")
            if not token:
                return out
