"""Coste de los fills PAPER de momo (QQQ/PSQ) frente al precio con el que decidio, con barras de Alpaca.
Sustituye a la version del 8-10 dic, cuya referencia salia de otra fuente. Descriptivo, N 0.
Referencia principal: cierre de la barra de 5 min IEX que termina en la hora de decision (la que usa server/momentum.py).
Contraste: cierre de la barra de 1 min SIP que termina a la misma hora.
Ordenes: intradia (a mercado), cierre (cls, a partir de las 15:58 ET) y arrastre (venta sin compra ese dia); no se mezclan.
coste_pb > 0 = peor que la referencia. El repo es publico: SOLO cifras agregadas, ningun precio.
Uso: python rev16_fill_momo_alpaca.py [--sintetico]
"""
import csv
import hashlib
import io
import json
import os
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
ET = ZoneInfo("America/New_York")
FILLS_SHA = "039d1d5435c27b98f96268288f36d33bd8d23519"      # main, data/fills.csv (fills propios, ya publicos)


def git(*a):
    return subprocess.run(["git", "-C", ROOT, *a], capture_output=True, check=True).stdout


def load_fills():
    try:
        return git("show", f"{FILLS_SHA}:data/fills.csv")
    except subprocess.CalledProcessError:                   # el checkout de Actions solo trae un commit
        git("fetch", "-q", "--depth=1", "origin", FILLS_SHA)
        return git("show", f"{FILLS_SHA}:data/fills.csv")


def orders_from(text):
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r["strategy"] != "momo":
            continue
        t = datetime.strptime(r["time_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ET)
        o = out.setdefault(r["order_id"], {"sym": r["symbol"], "side": r["side"], "qty": 0.0, "val": 0.0, "t": t})
        q = float(r["qty"])
        o["qty"] += q
        o["val"] += q * float(r["price"])
        o["t"] = min(o["t"], t)
    res = sorted(out.values(), key=lambda o: o["t"])
    for o in res:
        bought = sum(x["qty"] for x in res if x["sym"] == o["sym"] and x["side"] == "buy"
                     and x["t"].date() == o["t"].date() and x["t"] < o["t"])
        if (o["t"].hour, o["t"].minute) >= (15, 58):
            o["grupo"] = "cierre"
        elif o["side"] == "sell" and bought == 0:
            o["grupo"] = "arrastre"
        else:
            o["grupo"] = "intradia"
    return res


def bar_close(api, sym, start, minutes, feed):
    """Cierre de la barra que empieza en `start`; None si no existe (no se rellena)."""
    a = start.astimezone(timezone.utc)
    got = api.stock_bars([sym], f"{minutes}Min", a, a + timedelta(minutes=minutes) - timedelta(seconds=1), feed=feed)
    for b in got.get(sym, []):
        t = b["t"] if isinstance(b["t"], datetime) else datetime.fromisoformat(str(b["t"]).replace("Z", "+00:00"))
        if t == a:
            return float(b["c"])
    return None


def median(x):
    x = sorted(x)
    n = len(x)
    return None if not n else (x[n // 2] if n % 2 else (x[n // 2 - 1] + x[n // 2]) / 2)


def summarize(orders, key):
    out = {}
    for g in ("intradia", "cierre", "arrastre"):
        for s in ("QQQ", "PSQ", "todos"):
            sel = [o for o in orders if o["grupo"] == g and (s == "todos" or o["sym"] == s)]
            have = [o for o in sel if o.get(key) is not None]
            if not sel:
                continue
            bp = [(1 if o["side"] == "buy" else -1) * (o["val"] / o["qty"] / o[key] - 1) * 1e4 for o in have]
            usd = [(1 if o["side"] == "buy" else -1) * (o["val"] / o["qty"] - o[key]) * o["qty"] for o in have]
            value = sum(o["val"] for o in have)
            out[f"{g}|{s}"] = {"ordenes": len(sel), "sin_barra": len(sel) - len(have),
                               "mediana_pb": median(bp) if len(bp) >= 3 else None,
                               "p25_pb": statistics.quantiles(bp, n=4, method="inclusive")[0] if len(bp) >= 3 else None,
                               "p75_pb": statistics.quantiles(bp, n=4, method="inclusive")[2] if len(bp) >= 3 else None,
                               "media_pb": sum(bp) / len(bp) if len(bp) >= 3 else None,
                               "ponderada_pb": sum(usd) / value * 1e4 if len(bp) >= 3 else None,
                               "usd": sum(usd) if len(bp) >= 3 else None}
    return out


class Fake:
    def stock_bars(self, symbols, timeframe, start, end=None, feed=None):
        return {symbols[0]: [{"t": start, "c": 100.0}]}


def main():
    synth = "--sintetico" in sys.argv
    if synth:
        head = "time_utc,strategy,symbol,side,qty,price,value,order_id,fill_id\n"
        rows = [("15:05:24", "buy", 100.01), ("16:05:24", "sell", 99.99), ("17:05:24", "buy", 100.01),
                ("20:59:58", "sell", 100.0)]
        raw = (head + "".join(f"2026-12-08 {t},momo,QQQ,{s},10,{p},{10 * p},o{i},\n"
                              for i, (t, s, p) in enumerate(rows))).encode()
        api = Fake()
    else:
        raw = load_fills()
        from alpaca_api import Alpaca
        api = Alpaca(feed="sip")
    orders = orders_from(raw.decode("utf-8"))
    for o in orders:
        end = o["t"].replace(second=0, microsecond=0)
        end -= timedelta(minutes=end.minute % 5)
        o["iex5"] = bar_close(api, o["sym"], end - timedelta(minutes=5), 5, "iex")
        o["sip1"] = bar_close(api, o["sym"], end - timedelta(minutes=1), 1, "sip")
    res = {"iex_5min": summarize(orders, "iex5"), "sip_1min": summarize(orders, "sip1")}
    if synth:
        r = res["iex_5min"]
        assert r["intradia|QQQ"]["ordenes"] == 3 and abs(r["intradia|QQQ"]["mediana_pb"] - 1) < 0.01, r
        assert r["cierre|QQQ"]["ordenes"] == 1 and r["cierre|QQQ"]["mediana_pb"] is None
    run_id = "sintetico" if synth else os.environ.get("GITHUB_RUN_ID", "local")
    man = {"tipo": "DATOS INVENTADOS" if synth else "PAPER (fills reales de paper, cuenta 1) frente a barras de Alpaca",
           "run": run_id, "sha_codigo": os.environ.get("GITHUB_SHA", "local"),
           "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "fills_commit": "inventado" if synth else FILLS_SHA, "fills_sha256": hashlib.sha256(raw).hexdigest(),
           "ordenes": len(orders), "desde": str(orders[0]["t"].date()), "hasta": str(orders[-1]["t"].date()),
           "nota": "grupos con menos de 3 ordenes: sin cifra (no publicar precios por orden)",
           "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    body = json.dumps({"manifiesto": man, "resultados": res}, indent=1)
    print(body)
    if not synth:
        out = os.path.join(ROOT, "results", "rev16")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"fill_momo_alpaca_{run_id}.json"), "x", encoding="utf-8") as f:
            f.write(body)


if __name__ == "__main__":
    main()
