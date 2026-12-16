"""backtest/f4_eventos_ug.py: modo sintetico, sin red. Wilson, hora ET, (u) y (g) con un caso a mano, y el assert de fecha maxima."""
import argparse
import importlib.util
import os

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("f4_eventos_ug", os.path.join(ROOT, "backtest", "f4_eventos_ug.py"))
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


def test_wilson_and_et_hour():
    lo, hi = E.wilson(5, 10)
    assert 0.23 < lo < 0.25 and 0.75 < hi < 0.77
    assert E.wilson(0, 0) == (None, None)
    assert E.aceptacion_et("2017-03-02", "2017-03-02T21:30:00Z").hour == 16        # invierno: UTC-5
    assert E.aceptacion_et("2017-07-05", "20:30:00").hour == 16                      # verano: UTC-4


def test_synthetic_run_has_only_aggregates():
    a = argparse.Namespace(sintetico=True, n_sint=100, efecto=0.0)
    r = E.correr(a)
    t = r["agregados"]["total"]
    assert r["n_eventos"] == 600 and 0 < t["u"]["pct"] < 100 and t["g"]["n"] > 0
    assert "NOEXISTE" not in str(r["agregados"])


def test_hand_case_u_and_g():
    f = pd.bdate_range("2018-01-02", periods=40)
    c = pd.Series(10.0, index=f); o = c.copy(); o.iloc[31] = 9.5                      # abre -5 % el dia 31 (cierre dia 30 = 10)
    v = pd.Series(1e6, index=f)
    raw = {"AAA": pd.DataFrame({"o": o, "h": c, "l": c, "c": c, "v": v})}
    U = pd.DataFrame(True, index=f, columns=["AAA"])
    dia = f[30]
    ev = pd.DataFrame([("AAA", str(dia.date()), f"{dia.date()}T22:00:00Z", "X"),      # despues de las 16:00 ET, hueco -5 %
                       ("AAA", str(dia.date()), f"{dia.date()}T15:00:00Z", "X"),      # antes del cierre: cuenta en u, no en g
                       ("ZZZ", str(dia.date()), f"{dia.date()}T22:00:00Z", "X")],     # sin barras
                      columns=["simbolo", "fecha", "aceptacion_utc", "clase"])
    df, cont = E.medir(ev, raw, f, U, ["AAA"])
    assert df["u"].tolist() == [True, True, False] and df["g_elegible"].tolist() == [True, False, False]
    assert df["g_hit"].tolist() == [True, False, False] and cont["sin_barras"] == 1


def test_event_after_tramo_is_refused():
    f = pd.bdate_range("2018-01-02", periods=5)
    ev = pd.DataFrame([("AAA", "2018-11-05", "2018-11-05T22:00:00Z", "X")], columns=["simbolo", "fecha", "aceptacion_utc", "clase"])
    with pytest.raises(AssertionError):
        E.medir(ev, {}, f, pd.DataFrame(index=f), [])
