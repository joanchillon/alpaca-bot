"""F4 barrido (backtest/f4_barrido.py): modo sintetico, sin red. Ruido puro no da candidatas, una deriva inyectada si, el canario
con fuga se detecta, 'solo supervivientes' marca todo como no candidato y nada posterior al tramo entra."""

import argparse
import importlib.util
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("f4_barrido", os.path.join(ROOT, "backtest", "f4_barrido.py"))
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


def args(**kw):
    a = dict(sintetico=True, n_sint=100, efecto=0.0, min_nombres=30, permutaciones=25, controles_azar=3, m_acum=60)
    a.update(kw)
    return argparse.Namespace(**a)


def test_noise_gives_no_candidate_and_canary_is_detected():
    r = F.correr(args())
    assert r["candidatas"] == []
    assert r["canario_ok"] and all(v["detectado"] for v in r["canario"].values())
    assert r["M"] == 16 and len(r["resultados"]) == 20                        # 16 celdas de M + 4 de control (beta, volatilidad)
    assert not r["cobertura"]["solo_supervivientes"] and not r["cobertura"]["motivos_cobertura"]


def test_injected_drift_gives_momentum_candidates():
    r = F.correr(args(efecto=0.003))
    assert "mom12_1|h5" in r["candidatas"] and "mom6_1|h21" in r["candidatas"]
    assert not any(k.startswith(F.CONTROLES) for k in r["candidatas"])        # los controles nunca son candidatos


def test_survivors_only_stops_without_results(monkeypatch):
    orig = F.sintetico

    def sin_inactivos(a, rng):
        raw, bajar, _, info = orig(a, rng)
        return raw, bajar, set(), {**info, "inactivos_ok": False}
    monkeypatch.setattr(F, "sintetico", sin_inactivos)
    r = F.correr(args(efecto=0.003))
    assert "parada" in r and "resultados" not in r and "candidatas" not in r
    assert r["parada"][0].startswith("solo supervivientes")


def test_nothing_after_the_tramo_is_loaded():
    a = args()
    raw, bajar, _, _ = F.sintetico(a, np.random.default_rng(1))
    s0 = next(iter(raw))
    extra = pd.DataFrame({"o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0}, index=[pd.Timestamp("2018-11-05")])
    raw[s0] = pd.concat([raw[s0], extra])
    fechas = F.construir(raw, lambda syms: {s: raw[s] for s in syms}, a)[0]
    assert fechas.max() <= F.TRAMO_FIN and fechas.min() >= F.TRAMO_INI


def test_signal_on_day_3_with_h1_counts_the_return_4_to_5():
    """Entrada al cierre de s+1 de verdad: senal solo el dia 3, h = 1 -> el unico peso vivo es el del dia 5 (retorno cierre 4 -> cierre 5)."""
    w = np.zeros((10, 2), dtype="float32")
    w[3, 0] = 1.0
    avg = F.media_h(w, 1)
    assert [int(i) for i in np.nonzero(avg[:, 0])[0]] == [5] and avg[5, 0] == 1.0
    avg5 = F.media_h(w, 5)                                                      # h = 5: dias 5..9
    assert [int(i) for i in np.nonzero(avg5[:, 0])[0]] == [5, 6, 7, 8, 9]
    ctx = argparse.Namespace(R0=np.array([[0.0, 0.0]] * 4 + [[0.01, 0.0], [0.02, 0.0]] + [[0.0, 0.0]] * 4, dtype="float32"))
    gl, gs, ent_l, ent_s, mask = F.evaluar_series(avg, np.zeros_like(avg), w, np.zeros_like(w), 1, ctx)
    assert abs(gl[5] - 0.02) < 1e-9 and gl[4] == 0                              # cuenta el retorno del dia 5, no el del 4
    assert ent_l[5] == 1.0 and ent_l[4] == 0                                    # el coste se paga el primer dia de tenencia


def test_etf_filter_by_exchange_and_name():
    lst = [{"symbol": "AAPL", "exchange": "NASDAQ", "name": "Apple Inc. Common Stock"},
           {"symbol": "SPY", "exchange": "ARCA", "name": "SPDR S&P 500 ETF Trust"},
           {"symbol": "QQQ", "exchange": "NASDAQ", "name": "Invesco QQQ Trust, Series 1"},
           {"symbol": "XYZ", "exchange": "BATS", "name": "Some Corp"},
           {"symbol": "ABC", "exchange": "NYSE", "name": "ProShares Ultra Fund"},
           {"symbol": "BNK", "exchange": "NYSE", "name": "Northern Trust Corporation"},
           {"symbol": "VTI", "exchange": "NASDAQ", "name": "Total Stock Market Index"},
           {"symbol": "NON", "exchange": "NYSE", "name": ""},
           {"symbol": "BRK.B", "exchange": "NYSE", "name": "Berkshire Hathaway"}]
    keep, c, _ = F.filtrar_activos(lst, "active")
    assert keep == {"AAPL"} and c["por_bolsa"] == 2 and c["sin_nombre_fuera"] == 1 and c["simbolo_no_alfabetico"] == 1
    assert c["por_nombre_ademas"] == 4 and c["caen_solo_por_trust_fund"] == 1 and c["trust_fund_total"] == 4   # Northern Trust cae solo por "Trust"


def test_inactive_assets_do_not_use_todays_exchange():
    lst = [{"symbol": "OLDA", "exchange": "OTC", "name": "Old Co Common Stock"}, {"symbol": "OLDB", "name": "Old B Inc"},
           {"symbol": "OLDC", "exchange": "OTC", "name": "Old ETF Fund"}, {"symbol": "OLDD", "exchange": "NYSE", "name": "Old D"}]
    keep, c, fuera = F.filtrar_activos(lst, "inactive")
    assert keep == {"OLDA", "OLDB", "OLDD"} and fuera == {"OLDA", "OLDB"} and c["inactivas_fuera_de_bolsa_ok_que_entran"] == 2


def test_known_etf_in_universe_stops_the_script_and_prints_no_results(capsys, monkeypatch):
    raw, bajar, ina, info = F.sintetico(args(), np.random.default_rng(3))
    raw["QQQ"] = next(iter(raw.values())).copy()
    monkeypatch.setattr(F, "sintetico", lambda aa, rr: (raw, bajar, ina, info))
    r = F.main(["--sintetico", "--n-sint", "100"])
    out = capsys.readouterr().out
    assert "parada" in r and "ETF conocido" in r["parada"][-1]
    assert "PARADA" in out and '"resultados"' not in out and '"candidatas"' not in out and '"canario"' not in out


def test_sp500_coverage_over_2pct_stops(monkeypatch):
    def cobertura_mala(M, raw, fechas, equiv=None):
        return {"pct_miembro_dias_sin_barras": 5.0, "miembro_dias": 1, "tickers_sin_ninguna_barra": 1, "tickers_distintos": 1, "ejemplos_sin_barras": []}
    monkeypatch.setattr(F, "cobertura_sp500", cobertura_mala)
    r = F.correr(args(efecto=0.003))
    assert "parada" in r and "resultados" not in r and any("S&P 500" in m for m in r["parada"])


def test_sp500_coverage_counts_alias_and_missing(tmp_path):
    csv = tmp_path / "sp.csv"
    csv.write_text('date,tickers\n2015-12-01,"FB,AAA,ZZZ"\n')
    fechas = pd.bdate_range("2016-01-04", "2016-01-08")
    M = F.sp500_matriz(fechas, str(csv))
    ix = pd.DataFrame({"c": 1.0}, index=fechas)
    out = F.cobertura_sp500(M, {"META": ix, "AAA": ix}, fechas)                 # FB se resuelve a META; ZZZ no tiene barras
    assert abs(out["pct_miembro_dias_sin_barras"] - 100 / 3) < 1e-6 and out["tickers_sin_ninguna_barra"] == 1


def test_power_flags_inconclusive_cells_and_sensitivity_is_informative():
    p = F.potencia_previa()
    assert len(p) == 16 and p["mom12_1|h21"]["no_concluyente"] and p["mom12_1|h21"]["potencia"] < 0.2
    r = F.correr(args())
    assert "sens_deslistadas_largo_c10" in r["resultados"]["rev5|h5"] and r["cobertura"]["desaparecidas_en_sensibilidad"] > 0
    assert "no_concluyente" in r["resultados"]["rev5|h5"]


def test_acquired_company_without_own_bars_counts_as_missing(tmp_path):
    csv = tmp_path / "sp.csv"
    csv.write_text('date,tickers\n2015-12-01,"MYL,RTN,AAA,HRS"\n')
    fechas = pd.bdate_range("2016-01-04", "2016-01-08")
    M = F.sp500_matriz(fechas, str(csv))
    ix = pd.DataFrame({"c": 1.0}, index=fechas)
    # VTRS (Viatris) y RTX existen, pero MYL (Mylan) y RTN (Raytheon, comprada) NO se mapean a ellos; HRS (Harris) si, a LHX
    out = F.cobertura_sp500(M, {"VTRS": ix, "RTX": ix, "LHX": ix, "AAA": ix}, fechas)
    assert out["tickers_sin_ninguna_barra"] == 2 and abs(out["pct_miembro_dias_sin_barras"] - 50.0) < 1e-6
    assert "MYL" not in F.ALIAS_SP500 and "RTN" not in F.ALIAS_SP500 and F.ALIAS_SP500["HRS"] == "LHX"


class ClienteFalso:
    """Imita api._paged_bars: con asof devuelve las barras del ticker historico; sin asof, nada."""
    def __init__(self, series):
        self.series, self.pedidos = series, []

    def _paged_bars(self, url, params):
        self.pedidos.append(dict(params))
        s = params["symbols"]
        if "asof" not in params or s not in self.series:
            return {}
        return {s: [{"t": pd.Timestamp(d, tz="America/New_York").to_pydatetime(), "o": p, "h": p, "l": p, "c": p, "v": 1.0}
                    for d, p in self.series[s]]}


def _dias(a, b, precio):
    return [(str(d.date()), precio + i * 0.1) for i, d in enumerate(pd.bdate_range(a, b))]


def _miembros(tickers_salida, fechas):
    M = pd.DataFrame(False, index=fechas, columns=list(tickers_salida))
    for t, salida in tickers_salida.items():
        M.loc[M.index <= pd.Timestamp(salida), t] = True
    return M


def test_asof_recovers_old_ticker_trims_after_exit_and_reports():
    fechas = pd.bdate_range("2016-01-04", "2016-06-30")
    M = _miembros({"TE": "2016-03-31", "STI": "2016-06-30", "NADA": "2016-06-30", "OK": "2016-06-30"}, fechas)
    api = ClienteFalso({"TE": _dias("2016-01-04", "2016-06-30", 20), "STI": _dias("2016-01-04", "2016-06-30", 50)})
    raw = {"OK": pd.DataFrame({"c": 1.0}, index=fechas)}
    inf, usados, cortes, equiv = F.recuperar_asof(lambda t, a: F.pedir_barras(api, [t], "raw", a)[t], M, raw)
    e = {x["ticker"]: x for x in inf}
    assert set(e) == {"TE", "STI", "NADA"}                                       # OK ya tenia barras: no se pide
    assert e["TE"]["asof"] == "2016-03-31" and e["STI"]["asof"] == "2016-06-30"
    assert [p["asof"] for p in api.pedidos if p["symbols"] == "TE"] == ["2016-03-31"]
    assert raw["TE"].index.max() <= pd.Timestamp("2016-03-31") and e["TE"]["barras_descartadas_tras_salida"] > 0
    assert e["STI"]["barras_descartadas_tras_salida"] == 0 and not e["STI"]["acaba_antes_de_salida"]
    assert e["NADA"]["vacia"] and "NADA" not in raw and usados == {"TE": "2016-03-31", "STI": "2016-06-30"}
    cob = F.cobertura_sp500(M, raw, fechas, equiv)
    assert cob["tickers_sin_ninguna_barra"] == 1 and cob["tickers_parciales"] == []


def test_asof_series_identical_to_existing_one_is_not_duplicated_and_partials_are_listed():
    fechas = pd.bdate_range("2016-01-04", "2016-06-30")
    M = _miembros({"OLD": "2016-06-30", "PAR": "2016-06-30"}, fechas)
    api = ClienteFalso({"OLD": _dias("2016-01-04", "2016-06-30", 30)})
    misma = F.pedir_barras(api, ["OLD"], "raw", "2016-06-30")["OLD"]
    raw = {"NEW": misma, "PAR": misma.iloc[:60]}
    inf, usados, _, equiv = F.recuperar_asof(lambda t, a: F.pedir_barras(api, [t], "raw", a)[t], M, raw)
    assert equiv == {"OLD": "NEW"} and "OLD" not in raw and usados == {}
    cob = F.cobertura_sp500(M, raw, fechas, equiv)
    assert cob["tickers_sin_ninguna_barra"] == 0 and [p["ticker"] for p in cob["tickers_parciales"]] == ["PAR"]
    assert abs(cob["tickers_parciales"][0]["pct_sin_barra"] - round((len(fechas) - 60) / len(fechas) * 100, 2)) < 1e-9


def test_alias_counts_and_fbhs():
    fechas = pd.bdate_range("2016-01-04", "2016-01-08")
    M = _miembros({"FBHS": "2016-01-08", "FB": "2016-01-08"}, fechas)
    ix = pd.DataFrame({"c": 1.0}, index=fechas)
    assert F.ALIAS_SP500["FBHS"] == "FBIN"
    assert F.cobertura_sp500(M, {"FBIN": ix, "META": ix}, fechas)["recuperados_por_alias"] == 2
