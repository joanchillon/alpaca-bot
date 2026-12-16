"""F4 barrido (backtest/f4_barrido.py): modo sintetico, sin red. Ruido puro no da candidatas, una deriva inyectada si, el canario
con fuga se detecta, 'solo supervivientes' marca todo como no candidato y nada posterior al tramo entra."""

import argparse
import importlib.util
import json
import os

import numpy as np
import pandas as pd
import pytest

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


def test_return_over_300pct_is_removed_from_stock_reference_and_signals():
    fechas = pd.bdate_range("2016-01-04", periods=320)
    ca = pd.DataFrame(100.0, index=fechas, columns=["A", "B"])
    j = 280
    ca.iloc[j:, 0] = 500.0                                                       # salto de +400 % en A (split mal ajustado)
    oa = ca.copy()
    U = pd.DataFrame(True, index=fechas, columns=["A", "B"])
    R, inval, lista = F.quitar_invalidas(ca.pct_change(fill_method=None), ca, U, ["A", "B"], fechas)
    assert np.isnan(R.iloc[j, 0]) and R.iloc[j, 1] == 0 and int(inval.values.sum()) == 1
    mkt = R.where(U).mean(axis=1).fillna(0.0)
    assert mkt.iloc[j] == 0                                                      # la referencia tampoco lo ve (solo B)
    assert lista == [{"ticker": "A", "fecha": str(fechas[j].date()), "tramo": "mas de +300 %", "causa_probable": "movimiento real o dato malo",
                      "en_universo": True, "anulado": True}]
    sin_ajustar_plano = pd.DataFrame(100.0, index=fechas, columns=["A", "B"])      # sin ajustar no salta: ajuste dudoso
    assert F.quitar_invalidas(ca.pct_change(fill_method=None), sin_ajustar_plano, U, ["A", "B"], fechas)[2][0]["causa_probable"] == "ajuste dudoso"
    vr = pd.DataFrame(1e6, index=fechas, columns=["A", "B"])
    s = F.senales(ca, oa, vr, vr * 100, R, mkt, inval)

    def anulados(nom):
        return [i for i in range(j - 30, len(fechas)) if np.isnan(s[nom].iloc[i, 0]) and not np.isnan(s[nom].iloc[i, 1])]
    assert anulados("rev5") == list(range(j, j + 5))
    assert anulados("rev21") == list(range(j, j + 21))
    assert anulados("noche_vs_dia") == list(range(j, j + 21))
    assert anulados("mom6_1") == list(range(j + 21, len(fechas)))                 # j+21 .. j+125, recortado al final
    assert anulados("mom12_1") == list(range(j + 21, len(fechas)))
    assert anulados("pico_volumen") == [] and anulados("tamano_pequeno") == []    # no usan la rentabilidad
    for h in (5, 21):
        f = F.fuga(ca, h, inval)
        malos = [i for i in range(len(fechas) - h - 1) if np.isnan(f.iloc[i, 0])]
        assert malos == list(range(j - 1 - h, j - 1))                             # exactamente las cohortes que tendrian el salto


def test_cell_without_data_is_null_without_dsr_or_p():
    r = F.correr(args(min_nombres=1000))                                          # ninguna fecha llega al minimo
    for k, v in r["resultados"].items():
        lc = v["c10"]["largo_corto"]
        assert v["no_medida"] and lc["t_min"] is None and lc["media_diaria_pb"] is None and lc["vol_anual_pct"] is None
        if "candidata" in v:
            assert v["p_permutacion"] is None and v["p_una_cola"] is None and v["dsr_M16"] is None and v["dsr_M_acumulado"] is None
            assert v["razones_no_candidata"] == ["no medida"] and not v["candidata"]
    assert r["candidatas"] == [] and r["M"] == 16 and not r["canario_ok"]


def test_volatility_of_each_leg_and_jump_in_full_run(monkeypatch):
    orig = F.sintetico

    def con_salto(a, rng):
        raw, bajar, ina, info = orig(a, rng)
        d = raw["S001"].copy()
        d.iloc[400:, :4] *= 5
        raw["S001"] = d
        return raw, bajar, ina, info
    monkeypatch.setattr(F, "sintetico", con_salto)
    r = F.correr(args())
    assert [(x["ticker"], x["anulado"]) for x in r["saltos"] if x["anulado"]] == [("S001", True)]
    c = r["resultados"]["rev5|h5"]["c10"]
    assert all(0 < c[leg]["vol_anual_pct"] < 40 for leg in ("largo", "corto", "largo_corto"))


# Unicos numeros admitidos junto a un ticker: recuentos de dias/barras de cobertura (nunca precios ni rentabilidades)
RECUENTOS = {"barras", "barras_descartadas_tras_salida", "miembro_dias", "sin_barra", "pct_sin_barra", "puntos_del_total"}


def _por_accion(x):
    if isinstance(x, dict):
        if "ticker" in x:
            yield x
        for v in x.values():
            yield from _por_accion(v)
    elif isinstance(x, list):
        for v in x:
            yield from _por_accion(v)


def test_output_json_has_no_numeric_value_per_stock(monkeypatch, capsys):
    orig = F.sintetico

    def con_salto(a, rng):
        raw, bajar, ina, info = orig(a, rng)
        d = raw["S001"].copy()
        d.iloc[400:, :4] *= 5
        d.iloc[500:, :4] *= 2.5
        raw["S001"] = d
        asof = {"intentos": [{"ticker": "ZZZ", "asof": "2016-06-30", "vacia": False, "barras": 10}]}
        return raw, bajar, ina, {**info, "asof": asof}
    monkeypatch.setattr(F, "sintetico", con_salto)
    F.main(["--sintetico", "--n-sint", "100"])
    d = json.loads(capsys.readouterr().out)
    filas = list(_por_accion(d))
    saltos = d["manifiesto"]["rentabilidades_sobre_100pct"]
    assert saltos and {x["tramo"] for x in saltos} == {"mas de +300 %", "+100 a +300 %"}
    for fila in filas:
        numericos = {k for k, v in fila.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        assert numericos <= RECUENTOS, sorted(numericos)
    assert all(set(x) == {"ticker", "fecha", "tramo", "causa_probable", "en_universo", "anulado"} for x in saltos)


def test_failure_log_shows_type_and_place_but_no_values(monkeypatch, capsys):
    def revienta(argv=None):
        raise ValueError("precio 123.456 de AAPL")
    monkeypatch.setattr(F, "main", revienta)
    with pytest.raises(SystemExit):
        F.ejecutar([])
    out = capsys.readouterr()
    assert "ERROR: ValueError" in out.err and "123.456" not in out.err + out.out and "AAPL" not in out.err + out.out
