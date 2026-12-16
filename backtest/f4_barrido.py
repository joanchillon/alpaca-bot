"""
F4 barrido de acciones de EE. UU. (diario), Alpaca tester, campana del 16 dic 2026. EXPLORACION, no resultado.
Lista cerrada de cortes M = 16 (8 senales x horizontes 5 y 21 dias habiles) declarada en research/registro/EXPLORACION.md
(F4, adendas v1.10 y v1.11) antes de mirar datos. Beta baja 252 d y volatilidad idiosincratica baja 63 d van SOLO como
control (familia de A-LV, cerrada), fuera de M, de BH y de los candidatos.
Ya cerradas y NO repetidas aqui (se citan): A-REV10, A-REV-VOLBAJO, A-HUECO-NOTICIA, A-TUG (reversiones y huecos ya mirados
en este tramo; por eso el DSR se da tambien con el M acumulado, parametro --m-acum, de N_ACUMULADO.md seccion Alpaca).

Tramo: 2016-01-04 -> 2018-10-31 (assert de fecha maxima; nunca se carga nada posterior).
Universo de cada fecha s (datos hasta el cierre de s): precio SIN AJUSTAR >= 5 $ y volumen en dolares medio de 20 dias >= 5 M$.
ETF fuera (por bolsa y por nombre; conteos en el manifiesto). Miembros del S&P 500 sin barras con su ticker de hoy: se pide el ticker
historico con asof, cortando las barras posteriores a su salida del indice; el manifiesto informa asof
usado, respuestas vacias, recuperados por asof y por alias, y los tickers con barras parciales. Se piden tambien los activos inactivos. El script PARA, sin calcular ni mostrar ningun resultado (solo manifiesto de cobertura y motivo), si:
(a) los miembros-dia del S&P 500 (backtest/ref/sp500_history.csv, con equivalencias de ticker en ALIAS_SP500) sin barras diarias > 2 %
(regla del 10 dic), o (b) los simbolos del universo que hoy estan inactivos son < 15 % (o el endpoint no da inactivos): solo supervivientes.
Si el % de accion-dias sin precio de una celda pasa del 2 %, esa celda no puede ser candidata. Sensibilidad informativa: las acciones que
desaparecen caen un 30 % ese dia (solo pata larga); no decide. Potencia previa de las 16 celdas en el manifiesto (< 0,5 = no concluyente).
Calendario: la senal se calcula con datos hasta el cierre de s; entrada al cierre de s+1 (un dia de retraso: el primer retorno que cuenta es
el del dia s+2); mantiene h dias
(5 o 21), con una cohorte nueva cada dia (1/h del capital). Largo = decil superior, corto = decil inferior, pesos iguales.
Direccion fijada de antemano: momentum 12-1 y 6-1 largo los altos; reversion 5 d y 21 d largo los perdedores; tamano pequeno
(menos volumen en dolares) largo; pico de volumen (vol 5 d / 60 d) largo los altos; hueco de apertura: solo acciones con
|hueco| >= 2 %, largo los que abren a la baja (reversion); noche 21 d vs dia 21 d: largo los de mayor (noche - dia) (continuacion).
Coste 10 pb por lado (estres 20 pb): ida y vuelta de cada cohorte; sin coste de prestamo del corto (declarado).
Comparacion: regresion del neto diario sobre el igual ponderado del universo (alfa = misma beta); t con errores agrupados por
semana ISO y, ademas, por bloques de max(5, h) dias (la cohorte solapada infla la t semanal con h = 21): se usa el MENOR de los dos.
DSR (Bailey-Lopez de Prado) con M = 16 y con M acumulado, con T efectivo = dias / h y varianza del SR bajo la nula (1/T efectivo);
la variante con la varianza entre las 16 celdas se informa aparte (no decide: la inflan las celdas con efecto fuerte). BH q 0,10 sobre las 16 celdas (p de una cola).
Permutacion: reasignacion aleatoria de las posiciones a otras acciones (misma permutacion todas las fechas, conserva la persistencia
de la senal y rompe su relacion con el retorno), una cola, semilla fija. (Un desplazamiento temporal no sirve: una senal persistente lo sobrevive.)
Canario: senal con fuga sintetica (retorno futuro de la cohorte) que debe detectarse (t > 5); si no, el run no vale.
Control de entradas al azar: senales aleatorias con semilla; un candidato debe superar tambien la t maxima de los controles.
Candidata = no solo-supervivientes, <= 2 % sin precio, pasa BH, permutacion <= 0,05, DSR(M=16 y M acumulado) >= 0,95, alfa > 0 con coste 20 pb,
t por encima de los controles al azar, y el canario detectado. Lo que pase es CANDIDATO, no resultado: sigue tesis, registro y las
cuatro pruebas de research/registro/ROBUSTEZ.md (meseta, costes x2, sin las 5 mejores operaciones, control al azar).
Dato invalido: rentabilidad diaria ajustada > +300 % (split mal ajustado) = sin dato en la accion y en la referencia, y se anulan los dias
de las senales cuyas ventanas la usan; las > +100 % se listan en el manifiesto (solo informar, SIN precios ni rentabilidades). Celdas con menos de 30 dias: "no medida"
(cifras vacias, sin p de permutacion ni DSR).
Sesgos conocidos y declarados: retorno NaN = 0 (una deslistada pierde su caida final: optimista); ETF y acciones no se distinguen
en la lista de Alpaca; la lista de activos es la de hoy (cambios de ticker pueden perder historia).
El repo es publico: no se guarda ningun precio ni dato por accion, SOLO agregados.
Datos: Alpaca (feed sip) con la clave de solo datos (A 3.1). Uso: python f4_barrido.py [--sintetico] [--m-acum N] [--efecto X]
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import traceback
import warnings
from datetime import datetime, timezone
from statistics import NormalDist

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

TRAMO_INI = pd.Timestamp("2016-01-04")
TRAMO_FIN = pd.Timestamp("2018-10-31")
HORIZONTES = (5, 21)
COSTE, COSTE_ESTRES = 0.0010, 0.0020          # por lado
Q_BH, SEMILLA = 0.10, 20261216
MIN_PRECIO, MIN_DOLARES = 5.0, 5e6
UMBRAL_SIN_PRECIO = 0.02
N_ND = NormalDist()
UMBRAL_INACTIVAS_UNIVERSO = 0.15              # % del universo (simbolos que alguna vez entran) que hoy esta inactivo; menos = solo supervivientes
UMBRAL_SP500_SIN_BARRAS = 0.02                # regla del 10 dic: > 2 % de miembro-dias del S&P 500 sin barras -> ninguna celda candidata
RENT_INVALIDA = 3.0                           # rentabilidad diaria ajustada > +300 %: dato invalido (fijado tras el run 49750736151, Validador)
RENT_A_LISTAR = 1.0                           # > +100 %: se listan en el manifiesto (solo informar)
CAIDA_DESLISTADA = -0.30                      # sensibilidad informativa: dia en que la accion desaparece
BOLSAS_OK = ("NYSE", "NASDAQ", "AMEX")        # ARCA, BATS (y NYSEARCA, OTC...) fuera: ahi estan los ETF
NOMBRE_ETF = ("ETF", "ETN", "FUND", "FUNDS", "TRUST", "ISHARES", "PROSHARES", "SPDR", "VANGUARD", "INVESCO", "WISDOMTREE",
              "VANECK", "VICTORYSHARES", "INDEX", "DIREXION", "GLOBAL X", "FIRST TRUST", "SCHWAB", "POWERSHARES", "ULTRASHORT", "ULTRAPRO", "VELOCITYSHARES",
              "CURRENCYSHARES", "FLEXSHARES", "XTRACKERS", "X-TRACKERS", "GRAYSCALE", "BARCLAYS", "ARK ", "PIMCO", "SPROTT")
# Equivalencias de ticker historico -> ticker actual en Alpaca: SOLO cambios de nombre de la MISMA empresa (de memoria, publicable). Las empresas
# compradas o fusionadas (CXO, APC, TSS, STI, RTN, VIAB, GGP, LLL, WRK, DISCK, MYL...) se buscan por su propio ticker; sin barras = sin barras.
# MYL -> VTRS se quita: Viatris es una sociedad nueva (Upjohn + Mylan), no el cambio de nombre de Mylan.
ALIAS_SP500 = {"FB": "META", "PCLN": "BKNG", "ANTM": "ELV", "ABC": "COR", "CBS": "PARA", "UTX": "RTX", "WLTW": "WTW", "SYMC": "GEN",
               "COG": "CTRA", "JEC": "J", "BHGE": "BKR", "ARNC": "HWM", "DPS": "KDP", "TMK": "GL", "HCP": "DOC", "KORS": "CPRI",
               "DISCA": "WBD", "LB": "BBWI", "ADS": "BFH", "FLT": "CPAY", "PKI": "RVTY", "BBT": "TFC", "DWDP": "DD", "HRS": "LHX", "FBHS": "FBIN"}
# ETF conocidos de NASDAQ y NYSE que NO pueden estar en el universo: si alguno aparece, el script PARA.
ETF_CONOCIDOS = frozenset("""QQQ TLT IEF IBB SMH SPY IWM XLF GLD SLV DIA VTI VOO EEM EFA HYG LQD XLE XLK XLV XLY XLP XLI XLU XLB XLRE ARKK SOXX XBI
KRE GDX USO TQQQ SQQQ SPXL SPXS UVXY VXX AGG BND VNQ SHY TIP IYR SDS SSO QLD PSQ SH MDY IJH IJR VEA VWO XOP XME ITB IYT""".split())
# Potencia previa de cada celda (formula de tools/potencia.py: t = efecto/sd*sqrt(n), potencia = P(t >= 2); efecto y sd escalados al horizonte
# a partir de 0,5 %/21 d (mitad de una tesis de 1 %/mes) y sd 4 %/21 d; n = periodos no solapados utiles tras el calentamiento).
WARM = {"mom12_1": 252, "mom6_1": 126, "rev5": 5, "rev21": 21, "tamano_pequeno": 20, "pico_volumen": 60, "hueco_reversion": 1, "noche_vs_dia": 21,
        "beta_baja_252": 252, "volidio_baja_63": 63}
DIAS_TRAMO_HABILES = 712                      # 2016-01-04..2018-10-31 sin festivos de la bolsa (aprox.)

SENALES = ("mom12_1", "mom6_1", "rev5", "rev21", "tamano_pequeno", "pico_volumen", "hueco_reversion", "noche_vs_dia")
CONTROLES = ("beta_baja_252", "volidio_baja_63")


# ------------------------------------------------------------------ utilidades
def sha_codigo():
    s = os.environ.get("GITHUB_SHA")
    if s:
        return s
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    except Exception:
        return "desconocido"


def phi(x):
    return N_ND.cdf(x)


def p_una_cola(t):
    return 1.0 - phi(t)


def ols_cluster(y, x, grupos):
    """y ~ a + b*x con errores agrupados. Devuelve alfa, beta, t_alfa."""
    if len(y) < 30 or np.std(x) == 0:
        return float("nan"), float("nan"), float("nan")
    X = np.column_stack([np.ones(len(y)), x])
    xtx_inv = np.linalg.inv(X.T @ X)
    b = xtx_inv @ X.T @ y
    e = y - X @ b
    meat = np.zeros((2, 2))
    for g in np.unique(grupos):
        s = X[grupos == g].T @ e[grupos == g]
        meat += np.outer(s, s)
    n_g = len(np.unique(grupos))
    meat *= n_g / max(n_g - 1, 1)
    v = xtx_inv @ meat @ xtx_inv
    se = math.sqrt(max(v[0, 0], 1e-30))
    return float(b[0]), float(b[1]), float(b[0] / se)


def dsr(serie, m, h, var_sr):
    """Deflated Sharpe: SR diario de la serie frente al SR esperado como maximo de m intentos (varianza entre intentos var_sr)."""
    n = len(serie)
    mu, sd = float(np.mean(serie)), float(np.std(serie, ddof=1))
    if sd == 0 or n < 30:
        return None, None
    sr = mu / sd
    z = (serie - mu) / sd
    g3, g4 = float(np.mean(z ** 3)), float(np.mean(z ** 4))
    em = 0.5772156649
    sr0 = math.sqrt(var_sr) * ((1 - em) * N_ND.inv_cdf(1 - 1 / m) + em * N_ND.inv_cdf(1 - 1 / (m * math.e)))
    t_eff = max(n / h, 2.0)
    den = math.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr * sr, 1e-9))
    return float(phi((sr - sr0) * math.sqrt(t_eff - 1) / den)), float(sr0)


def potencia_previa(dias=DIAS_TRAMO_HABILES):
    out = {}
    for h in HORIZONTES:
        for nom in SENALES:
            util = max(dias - max(WARM[nom], 20) - 2 - h, 0)
            n = util / h
            efecto, sd = 0.005 * h / 21, 0.04 * math.sqrt(h / 21)
            t = efecto / sd * math.sqrt(n) if n else 0.0
            pot = 1 - phi(2.0 - t)
            out[f"{nom}|h{h}"] = {"n_periodos": round(n, 1), "efecto": efecto, "sd": sd, "t_esperado": round(t, 2), "potencia": round(pot, 3),
                                  "n_para_50pct": round((2.0 * sd / efecto) ** 2), "no_concluyente": bool(pot < 0.5)}
    return out


def filtrar_activos(lst, estado="active"):
    """Lista de /v2/assets -> (simbolos que quedan, conteos por criterio, inactivas que entran fuera de NYSE/NASDAQ/AMEX). Ante la duda, fuera.
    Activas: bolsa NYSE/NASDAQ/AMEX, con nombre y sin nombre de ETF. Inactivas: la bolsa de hoy no se usa (OTC o sin bolsa entran si
    despues tienen barras SIP en el tramo); solo cuenta el nombre."""
    import re
    todo = [x.strip() for x in NOMBRE_ETF]
    rx = re.compile(r"(?<![A-Z0-9])(" + "|".join(re.escape(x) for x in todo) + r")(?![A-Z0-9])", re.I)
    rx_tf = re.compile(r"(?<![A-Z0-9])(TRUST|FUND|FUNDS)(?![A-Z0-9])", re.I)
    rx_otro = re.compile(r"(?<![A-Z0-9])(" + "|".join(re.escape(x) for x in todo if x not in ("TRUST", "FUND", "FUNDS")) + r")(?![A-Z0-9])", re.I)
    c = {"estado": estado, "total": len(lst), "por_bolsa": 0, "sin_nombre_fuera": 0, "por_nombre_ademas": 0, "por_nombre_total": 0,
         "trust_fund_total": 0, "caen_solo_por_trust_fund": 0, "simbolo_no_alfabetico": 0, "inactivas_fuera_de_bolsa_ok_que_entran": 0, "quedan": 0}
    keep, fuera = set(), set()
    for a in lst:
        sym, nom, exch = a.get("symbol", ""), str(a.get("name") or ""), a.get("exchange")
        nombre = bool(rx.search(nom))
        tf = bool(rx_tf.search(nom))
        c["por_nombre_total"] += nombre
        c["trust_fund_total"] += tf
        if estado == "active":
            if exch not in BOLSAS_OK:
                c["por_bolsa"] += 1
                continue
            if not nom.strip():
                c["sin_nombre_fuera"] += 1
                continue
        if nombre:
            c["por_nombre_ademas"] += 1
            c["caen_solo_por_trust_fund"] += int(tf and not rx_otro.search(nom))
            continue
        if not sym.isalpha():
            c["simbolo_no_alfabetico"] += 1
            continue
        keep.add(sym)
        if estado != "active" and exch not in BOLSAS_OK:
            fuera.add(sym)
    c["inactivas_fuera_de_bolsa_ok_que_entran"] = len(fuera)
    c["quedan"] = len(keep)
    return keep, c, fuera


def sp500_matriz(dias, ruta=None):
    """Miembros del S&P 500 por dia (backtest/ref/sp500_history.csv: date, tickers separados por coma)."""
    h = pd.read_csv(ruta or os.path.join(HERE, "ref", "sp500_history.csv"))
    h["date"] = pd.to_datetime(h["date"])
    h = h.sort_values("date")
    sets = [set(t.split(",")) for t in h["tickers"]]
    pos = np.searchsorted(h["date"].values.astype("datetime64[ns]"), np.array(dias, dtype="datetime64[ns]"), side="right") - 1
    cols = sorted(set().union(*[sets[i] for i in sorted(set(pos[pos >= 0]))]))
    idx = {c: i for i, c in enumerate(cols)}
    M = np.zeros((len(dias), len(cols)), dtype=bool)
    for r, p in enumerate(pos):
        if p >= 0:
            M[r, [idx[c] for c in sets[p]]] = True
    return pd.DataFrame(M, index=dias, columns=cols)


def cobertura_sp500(M, raw, fechas, equiv=None):
    """% de miembro-dias del S&P 500 sin barra diaria. Serie de cada ticker: la de su equivalencia (ALIAS_SP500) o, si no tiene, la del
    ticker historico (recuperada con asof) o la de la serie identica ya bajada (equiv). Lista tambien los tickers con barras PARCIALES."""
    cols, por_alias = {}, []
    for t in M.columns:
        r = ALIAS_SP500.get(t, t)
        if r in raw:
            k = r
            if r != t:
                por_alias.append(t)
        else:
            k = (equiv or {}).get(t)                     # nunca raw[t] a secas: hoy puede ser otra empresa
        cols[t] = raw[k]["c"].reindex(fechas) if k in raw else pd.Series(np.nan, index=fechas)
    cr = pd.DataFrame(cols).reindex(columns=M.columns)
    falta = M.values & cr.isna().values
    total = max(M.values.sum(), 1)
    sin_ninguna = [t for t in M.columns if cr[t].isna().all()]
    parciales = []
    for j, t in enumerate(M.columns):
        n_f, n_m = int(falta[:, j].sum()), int(M.values[:, j].sum())
        if n_f and t not in sin_ninguna:
            parciales.append({"ticker": t, "miembro_dias": n_m, "sin_barra": n_f, "pct_sin_barra": round(n_f / n_m * 100, 2),
                              "puntos_del_total": round(n_f / total * 100, 4)})
    parciales.sort(key=lambda x: -x["sin_barra"])
    return {"pct_miembro_dias_sin_barras": float(falta.sum() / total * 100), "miembro_dias": int(M.values.sum()),
            "tickers_sin_ninguna_barra": len(sin_ninguna), "tickers_distintos": int(M.shape[1]), "ejemplos_sin_barras": sin_ninguna[:30],
            "recuperados_por_alias": len(por_alias), "tickers_parciales": parciales,
            "pct_miembro_dias_de_parciales": float(sum(x["sin_barra"] for x in parciales) / total * 100)}


# ------------------------------------------------------------------ datos
def pedir_barras(api, syms, adj, asof=None):
    """Barras diarias SIP 2016-01-01..2018-10-31 de Alpaca (data API v2). asof (AAAA-MM-DD): el simbolo se interpreta como se llamaba
    ese dia (confirmado en el run 49750736151)."""
    from alpaca_api import DATA, iso
    from data import ET, with_backoff
    params = {"symbols": ",".join(syms), "timeframe": "1Day", "start": iso(datetime(2016, 1, 1, tzinfo=timezone.utc)),
              "end": iso(datetime(2018, 10, 31, 23, 59, 59, tzinfo=timezone.utc)), "limit": 10000, "feed": "sip", "adjustment": adj}
    if asof:
        params["asof"] = asof
    got = with_backoff(lambda: api._paged_bars(f"{DATA}/v2/stocks/bars", params))
    out = {}
    for s in syms:
        rows = got.get(s, [])
        if not rows and asof and len(syms) == 1 and len(got) == 1:        # por si la respuesta viene con el simbolo de hoy
            rows = next(iter(got.values()))
        if rows:
            df = pd.DataFrame(rows).set_index("t").sort_index()
            df = df[~df.index.duplicated(keep="last")][["o", "h", "l", "c", "v"]].astype("float64")
            df.index = df.index.tz_convert(ET).normalize().tz_localize(None)
        else:
            df = pd.DataFrame(columns=["o", "h", "l", "c", "v"], dtype="float64")
            df.index = pd.DatetimeIndex([])
        out[s] = df
    return out


def serie_identica(df, raw):
    """Clave de raw con la MISMA serie (mismos cierres en >= 99 % de >= 20 dias comunes), o None."""
    medio = df.index[len(df) // 2]
    for k, d in raw.items():
        if medio not in d.index or not np.isclose(d.at[medio, "c"], df.at[medio, "c"], rtol=1e-6):
            continue
        comun = df.index.intersection(d.index)
        if len(comun) >= min(20, len(df)) and np.isclose(df.loc[comun, "c"], d.loc[comun, "c"], rtol=1e-6).mean() >= 0.99:
            return k
    return None


def recuperar_asof(pedir, M, raw):
    """Para cada miembro del S&P 500 sin barras con su ticker de hoy, pide el ticker historico con asof = min(ultimo dia en el indice,
    2018-10-31) y descarta las barras posteriores a la salida del indice (el ticker puede ser hoy otra empresa). Anade a raw (una sola
    serie por empresa). Devuelve (informe, {ticker: asof usado}, {ticker: (salida o None)}, {ticker: clave de raw con su serie}).
    pedir(ticker, asof) -> DataFrame."""
    informe, usados, cortes, equiv = [], {}, {}, {}
    for t in M.columns:
        if ALIAS_SP500.get(t, t) in raw:
            continue
        dias = M.index[M[t].values]
        if not len(dias):
            continue
        salida = dias[-1]
        dentro_al_final = salida >= M.index[-1]
        asof = min(salida, TRAMO_FIN).strftime("%Y-%m-%d")
        e = {"ticker": t, "asof": asof, "salida_indice": None if dentro_al_final else str(salida.date())}
        try:
            df = pedir(t, asof)
        except Exception as ex:                   # p. ej. el parametro no se acepta: queda informado, sin barras
            estado = getattr(ex, "status", None)          # sin el texto del error: el log y el manifiesto son publicos
            e.update({"error": type(ex).__name__ + (f" HTTP {int(estado)}" if estado else ""), "vacia": True, "barras": 0})
            informe.append(e)
            continue
        recibidas = len(df)
        if not dentro_al_final:
            df = df[df.index <= salida]
        e.update({"vacia": recibidas == 0, "barras": len(df), "barras_descartadas_tras_salida": recibidas - len(df),
                  "primera": str(df.index[0].date()) if len(df) else None, "ultima": str(df.index[-1].date()) if len(df) else None})
        if len(df):
            e["acaba_antes_de_salida"] = bool((min(salida, M.index[-1]) - df.index[-1]).days > 10)
            dup = serie_identica(df, raw)
            if dup:
                e["duplicada_de"] = dup
                equiv[t] = dup
            else:
                raw[t] = df
                equiv[t] = t
                usados[t] = asof
                cortes[t] = None if dentro_al_final else salida
        informe.append(e)
    return informe, usados, cortes, equiv


def cargar_real(args):
    from alpaca_api import Alpaca, AlpacaError
    from data import _load, _save
    api = Alpaca(feed="sip")
    info = {"activos_activos": None, "activos_inactivos": None, "inactivos_ok": False, "filtro_etf": {}}
    simbolos, inactivos = set(), set()
    for estado in ("active", "inactive"):
        try:
            lst = api._req("GET", f"{api.base}/v2/assets", params={"status": estado, "asset_class": "us_equity"})
            sel, cuenta, fuera = filtrar_activos(lst, estado)
            simbolos |= sel
            if estado == "inactive":
                info["_inact_fuera_bolsa"] = fuera
            info["filtro_etf"][estado] = cuenta
            if estado == "inactive":
                inactivos = sel
                info["inactivos_ok"] = len(sel) > 0
            info[f"activos_{'activos' if estado == 'active' else 'inactivos'}"] = len(sel)
        except AlpacaError as e:
            info[f"error_{estado}"] = f"HTTP {e.status}"
    # tambien los miembros del S&P 500 del tramo (con su ticker equivalente), para medir la cobertura
    Msp = sp500_matriz(pd.bdate_range(TRAMO_INI, TRAMO_FIN))
    simbolos |= {ALIAS_SP500.get(t, t) for t in Msp.columns}
    simbolos = sorted(simbolos)

    def bajar(syms, adj):
        out = {}
        pendientes = []
        for s in syms:
            df = _load(f"f4_{adj}", s)
            if df is not None:
                out[s] = df
            else:
                pendientes.append(s)
        for i in range(0, len(pendientes), 100):
            chunk = pendientes[i:i + 100]
            got = pedir_barras(api, chunk, adj)
            for s in chunk:
                out[s] = got[s]
                _save(f"f4_{adj}", s, got[s])
            print(f"  {adj}: {min(i + 100, len(pendientes))}/{len(pendientes)}", flush=True)
        return out

    def con_asof(sym, asof, adj):
        df = _load(f"f4_{adj}_asof", f"{sym}_{asof}")
        if df is None:
            df = pedir_barras(api, [sym], adj, asof)[sym]
            _save(f"f4_{adj}_asof", f"{sym}_{asof}", df)
        return df

    raw = bajar(simbolos, "raw")
    raw = {s: d for s, d in raw.items() if len(d)}
    informe, usados, cortes, equiv = recuperar_asof(lambda t, a: con_asof(t, a, "raw"), Msp, raw)
    info["asof"] = {"intentos": informe,
                    "recuperados": len(usados), "duplicados_de_otra_serie": sum(1 for k, v in equiv.items() if k != v), "vacias": sum(1 for e in informe if e["vacia"])}
    info["_equiv"] = equiv

    def bajar_adj(syms):
        syms = list(syms)
        out = bajar([x for x in syms if x not in usados], "all")
        for x in syms:
            if x in usados:
                df = con_asof(x, usados[x], "all")
                out[x] = df if cortes[x] is None else df[df.index <= cortes[x]]
        return out

    return raw, bajar_adj, inactivos, info


def sintetico(args, rng):
    fechas = pd.bdate_range(TRAMO_INI, TRAMO_FIN)
    n, T = args.n_sint, len(fechas)
    mu = rng.normal(0, args.efecto, n) if args.efecto else np.zeros(n)         # deriva propia de cada accion (efecto inyectado)
    ret = rng.normal(0, 0.02, (T, n)) + mu
    c = rng.uniform(20, 100, n) * np.exp(np.cumsum(ret, axis=0))
    gap = rng.normal(0, 0.02, (T, n))
    o = np.vstack([c[0], c[:-1]]) * (1 + gap)
    v = 2e6 * np.exp(rng.normal(0, 0.5, (T, n)))
    fin = np.full(n, T)
    inactivos = set()
    for j in rng.choice(n, max(n // 5, 3), replace=False):                     # deslistadas inventadas
        fin[j] = int(rng.integers(T // 3, T - 5))
        inactivos.add(f"S{j:03d}")
    raw = {}
    for j in range(n):
        k = fin[j]
        raw[f"S{j:03d}"] = pd.DataFrame({"o": o[:k, j], "h": c[:k, j], "l": c[:k, j], "c": c[:k, j], "v": v[:k, j]}, index=fechas[:k])
    return raw, (lambda syms: {s: raw[s] for s in syms}), inactivos, {"activos_activos": n - len(inactivos),
                                                                      "activos_inactivos": len(inactivos), "inactivos_ok": True}


# ------------------------------------------------------------------ matrices y senales
def matriz(d, col, fechas, simbolos):
    m = pd.DataFrame({s: d[s][col] for s in simbolos if s in d}).reindex(index=fechas, columns=simbolos)
    return m.astype("float32")


def universo(raw):
    """Fechas, universo y volumenes SIN ajustar; no necesita rentabilidades ni barras ajustadas."""
    fechas = pd.DatetimeIndex(sorted({x for d in raw.values() for x in d.index}))
    fechas = fechas[(fechas >= TRAMO_INI) & (fechas <= TRAMO_FIN)]
    assert fechas.max() <= TRAMO_FIN, "fecha posterior al tramo"
    simbolos = sorted(raw)
    cr, vr = matriz(raw, "c", fechas, simbolos), matriz(raw, "v", fechas, simbolos)
    dv20 = (cr * vr).rolling(20, min_periods=20).mean()
    U = (cr >= MIN_PRECIO) & (dv20 >= MIN_DOLARES)                              # precio sin ajustar, conocido al cierre de s
    keep = list(U.columns[U.any(axis=0).values])
    return fechas, keep, cr[keep], vr[keep], dv20[keep], U[keep]


def ajustadas(bajar_adj, fechas, keep):
    adj = bajar_adj(keep)
    ca, oa = matriz(adj, "c", fechas, keep), matriz(adj, "o", fechas, keep)
    assert max(ca.index.max(), oa.index.max()) <= TRAMO_FIN
    return ca, oa


def construir(raw, bajar_adj, args):
    fechas, keep, cr, vr, dv20, U = universo(raw)
    ca, oa = ajustadas(bajar_adj, fechas, keep)
    return fechas, keep, cr, vr, dv20, U, ca, oa


def anular_ventana(sig, inval, desde, hasta):
    """NaN en la senal del dia s si hay un dia invalido j con s - hasta <= j <= s - desde (es decir, s en [j+desde, j+hasta])."""
    if inval is None or not inval.values.any():
        return sig
    malo = inval.astype("float32").shift(desde).rolling(hasta - desde + 1, min_periods=1).sum() > 0
    return sig.mask(malo)


def senales(ca, oa, vr, dv20, R, mkt, inval=None):
    """inval: dias con rentabilidad invalida (ya NaN en R). Se anulan los dias de cada senal cuya ventana de precios usa ese salto.
    tamano y pico de volumen no usan la rentabilidad ajustada: no cambian."""
    s = {}
    s["mom12_1"] = ca.shift(21) / ca.shift(252) - 1
    s["mom6_1"] = ca.shift(21) / ca.shift(126) - 1
    s["rev5"] = -(ca / ca.shift(5) - 1)
    s["rev21"] = -(ca / ca.shift(21) - 1)
    s["tamano_pequeno"] = -np.log(dv20.where(dv20 > 0))
    s["pico_volumen"] = vr.rolling(5, min_periods=5).mean() / vr.rolling(60, min_periods=60).mean()
    hueco = oa / ca.shift(1) - 1
    s["hueco_reversion"] = (-hueco).where(hueco.abs() >= 0.02)
    noche = hueco
    dia = ca / oa - 1
    s["noche_vs_dia"] = noche.rolling(21, min_periods=21).sum() - dia.rolling(21, min_periods=21).sum()
    for w, nom in ((252, "beta"), (63, "idio")):
        mp = max(int(0.8 * w), 20)
        mr = R.mul(mkt, axis=0).rolling(w, min_periods=mp).mean() - R.rolling(w, min_periods=mp).mean() * mkt.rolling(w, min_periods=mp).mean().values[:, None]
        var_m = mkt.rolling(w, min_periods=mp).var()
        beta = mr.div(var_m.replace(0, np.nan), axis=0)
        if nom == "beta":
            s["beta_baja_252"] = -beta
        else:
            res = R - beta.mul(mkt, axis=0)
            s["volidio_baja_63"] = -res.rolling(w, min_periods=mp).std()
    ventanas = {"mom12_1": (21, 251), "mom6_1": (21, 125), "rev5": (0, 4), "rev21": (0, 20), "hueco_reversion": (0, 0),
                "noche_vs_dia": (0, 20), "beta_baja_252": (0, 251), "volidio_baja_63": (0, 62)}
    for nom, (a, b) in ventanas.items():
        s[nom] = anular_ventana(s[nom], inval, a, b)
    return s


def fuga(ca, h, inval=None):
    """Canario: retorno futuro de la cohorte (entrada al cierre de s+1, h dias): lo que una senal con fuga conoceria."""
    f = ca.shift(-(1 + h)) / ca.shift(-1) - 1
    return anular_ventana(f, inval, -(1 + h), -2)


def quitar_invalidas(R, cr, U, keep, fechas):
    """R sin las rentabilidades > RENT_INVALIDA (NaN en la accion y por tanto en la referencia). Devuelve (R, mascara, lista > +100 %).
    La lista NO lleva ningun precio ni rentabilidad (repo publico, DECISIONS #36): ticker, fecha, tramo, causa probable y dos marcas."""
    Rsin = cr.pct_change(fill_method=None).values
    inval = R > RENT_INVALIDA
    Uprev = U.shift(1, fill_value=False).values
    previa = cr.shift(1).notna().values
    lista = []
    for i, j in zip(*np.nonzero((R > RENT_A_LISTAR).values)):
        if not previa[i, j]:
            causa = "hueco"                            # sin barra previa reciente
        elif Rsin[i, j] > RENT_A_LISTAR:
            causa = "movimiento real o dato malo"
        else:
            causa = "ajuste dudoso"
        lista.append({"ticker": keep[j], "fecha": str(fechas[i].date()), "tramo": "mas de +300 %" if inval.values[i, j] else "+100 a +300 %",
                      "causa_probable": causa, "en_universo": bool(Uprev[i, j]), "anulado": bool(inval.values[i, j])})
    return R.mask(inval), inval, lista


def pesos(sig, U, min_nombres):
    s = sig.where(U)
    r = s.rank(axis=1, pct=True)
    n = s.notna().sum(axis=1)
    ok = (n >= min_nombres).values[:, None]
    L = ((r >= 0.9) & ok).values
    S = ((r <= 0.1) & ok).values
    wl = L / np.maximum(L.sum(axis=1, keepdims=True), 1)
    ws = S / np.maximum(S.sum(axis=1, keepdims=True), 1)
    return wl.astype("float32"), ws.astype("float32")


def media_h(w, h):
    """Peso medio de las h cohortes vivas el dia d. La senal de la fila e se conoce al cierre de e; la entrada es al cierre de e+1
    y el primer retorno que cuenta es el del dia e+2 (cierre e+1 -> cierre e+2): filas d-1-h..d-2."""
    cs = np.vstack([np.zeros((1, w.shape[1]), dtype="float32"), np.cumsum(w, axis=0, dtype="float64").astype("float32")])
    idx = np.arange(w.shape[0])
    return (cs[np.maximum(idx - 1, 0)] - cs[np.maximum(idx - 1 - h, 0)]) / h


class Ctx:
    pass


def evaluar_series(Wl, Ws, wl, ws, h, ctx):
    """Series diarias (largo, corto como beneficio, largo-corto) brutas y con coste 10 y 20 pb; mascara de dias completos."""
    gl = (Wl * ctx.R0).sum(axis=1).astype("float64")
    gs = -(Ws * ctx.R0).sum(axis=1).astype("float64")
    sl, ss = Wl.sum(axis=1), Ws.sum(axis=1)
    mask = (sl > 0.999) & (ss > 0.999)
    ent_l = np.concatenate([[0.0, 0.0], wl.sum(axis=1)[:-2]])           # el coste se paga el primer dia de tenencia (e+2)
    ent_s = np.concatenate([[0.0, 0.0], ws.sum(axis=1)[:-2]])
    return gl, gs, ent_l, ent_s, mask


def estadisticos(y, ctx, mask, h):
    yy, xx = y[mask], ctx.mkt[mask]
    sem, blq = ctx.semana[mask], (np.arange(mask.sum()) // max(5, h))
    if mask.sum() < 30:
        return {"dias": int(mask.sum()), "sin_datos": True, "media_diaria_pb": None, "anual_pct": None, "vol_anual_pct": None,
                "sharpe_anual": None, "alfa_anual_pct": None, "beta_vs_ew": None, "t_semanal": None, "t_bloques_h": None, "t_min": None}
    a, b, t_s = ols_cluster(yy, xx, sem)
    _, _, t_b = ols_cluster(yy, xx, blq)
    sd = float(np.std(yy, ddof=1)) if len(yy) > 2 else float("nan")
    return {"dias": int(mask.sum()), "media_diaria_pb": float(np.mean(yy) * 1e4), "anual_pct": float(np.mean(yy) * 252 * 100),
            "vol_anual_pct": sd * math.sqrt(252) * 100,
            "sharpe_anual": float(np.mean(yy) / sd * math.sqrt(252)) if sd else None, "alfa_anual_pct": a * 252 * 100,
            "beta_vs_ew": b, "t_semanal": t_s, "t_bloques_h": t_b, "t_min": float(min(t_s, t_b))}


def celda(sig, ctx, h, args, permutar=True, rng=None):
    wl, ws = pesos(sig, ctx.U, args.min_nombres)
    Wl, Ws = media_h(wl, h), media_h(ws, h)
    gl, gs, ent_l, ent_s, mask = evaluar_series(Wl, Ws, wl, ws, h, ctx)
    out = {"mask": mask}
    res = {}
    for nom, coste in (("c10", COSTE), ("c20", COSTE_ESTRES)):
        cl, cs_ = 2 * coste * ent_l / h, 2 * coste * ent_s / h
        res[nom] = {"largo": estadisticos(gl - cl, ctx, mask, h), "corto": estadisticos(gs - cs_, ctx, mask, h),
                    "largo_corto": estadisticos(gl + gs - cl - cs_, ctx, mask, h)}
    if ctx.R0s is not None and permutar:        # sensibilidad informativa: las que desaparecen caen un 30 % ese dia; solo pata larga
        gls = (Wl * ctx.R0s).sum(axis=1).astype("float64")
        res["sens_deslistadas_largo_c10"] = estadisticos(gls - 2 * COSTE * ent_l / h, ctx, mask, h)
    serie = (gl + gs - 2 * COSTE * (ent_l + ent_s) / h)[mask]
    medida = len(serie) >= 30
    res["no_medida"] = not medida
    # sin precio: dias de tenencia de las posiciones sin barra
    den = float((media_h(((wl > 0) | (ws > 0)).astype("float32"), h)).sum())
    sinp = float((media_h(((wl > 0) | (ws > 0)).astype("float32"), h) * ctx.NAN).sum() / den) if den else float("nan")
    res["pct_sin_precio"] = sinp * 100
    if permutar and not medida:
        res["p_permutacion"] = None
    elif permutar:
        stat0 = float(np.mean(serie))
        nul = []
        for _ in range(args.permutaciones):
            q = rng.permutation(Wl.shape[1])                       # reasigna las posiciones a otras acciones: rompe senal-retorno, conserva su persistencia
            g = (Wl[:, q] * ctx.R0).sum(axis=1) - (Ws[:, q] * ctx.R0).sum(axis=1)
            nul.append(float(np.mean((g - 2 * COSTE * (ent_l + ent_s) / h)[mask])))
        res["p_permutacion"] = float((1 + sum(x >= stat0 for x in nul)) / (1 + len(nul)))
    out["res"] = res
    out["serie"] = serie
    return out


# ------------------------------------------------------------------ principal
def correr(args):
    rng = np.random.default_rng(SEMILLA)
    raw, bajar_adj, inactivos, info = sintetico(args, rng) if args.sintetico else cargar_real(args)
    fechas, keep, cr, vr, dv20, U = universo(raw)
    T = len(fechas)
    # ---- cobertura y filtro de ETF: ANTES de bajar precios ajustados o calcular ninguna rentabilidad
    inact_fuera = info.pop("_inact_fuera_bolsa", set())
    equiv = info.pop("_equiv", {})
    n_inact_con_barras = len([x for x in inactivos if x in raw])
    frac_inact_univ = len(set(keep) & set(inactivos)) / max(len(keep), 1)
    if args.sintetico:
        sp = pd.DataFrame(True, index=fechas, columns=[x for x in sorted(raw) if len(raw[x]) == T][:40])
    else:
        sp = sp500_matriz(fechas)
    cob_sp = cobertura_sp500(sp, raw, fechas, equiv)
    etf_en_universo = sorted(set(keep) & ETF_CONOCIDOS)
    motivos_cob = []
    if not info.get("inactivos_ok") or frac_inact_univ < UMBRAL_INACTIVAS_UNIVERSO:
        motivos_cob.append("solo supervivientes (inactivas < 15 % del universo o endpoint sin inactivos)")
    if cob_sp["pct_miembro_dias_sin_barras"] > UMBRAL_SP500_SIN_BARRAS * 100:
        motivos_cob.append("S&P 500: miembro-dias sin barras > 2 %")
    if etf_en_universo:
        motivos_cob.append("ETF conocido en el universo: " + ",".join(etf_en_universo))
    cob = {"pct_universo_inactivo_hoy": frac_inact_univ * 100, "sp500": cob_sp, "motivos_cobertura": motivos_cob,
           "activos_inactivos_con_barras": n_inact_con_barras, "simbolos_con_barras": len(raw), "simbolos_en_universo_alguna_vez": len(keep),
           "inactivas_fuera_de_bolsa_ok_con_barras": len([x for x in inact_fuera if x in raw]), "etf_conocidos_en_universo": etf_en_universo,
           "dias": T, "universo_mediano": float(np.median(U.sum(axis=1))), **info}
    if motivos_cob:
        return {"parada": motivos_cob, "cobertura": cob, "fechas": fechas, "M": 16}
    solo_sup = False
    ca, oa = ajustadas(bajar_adj, fechas, keep)
    R, inval, saltos = quitar_invalidas(ca.pct_change(fill_method=None), cr, U, keep, fechas)
    Uprev = U.shift(1, fill_value=False)
    mkt = R.where(Uprev).mean(axis=1).fillna(0.0)                              # igual ponderado del universo (conocido el dia anterior)
    ctx = Ctx()
    ctx.U, ctx.mkt = U, mkt.values.astype("float64")
    ctx.R0 = np.nan_to_num(R.values, nan=0.0).astype("float32")
    ctx.NAN = (ca.isna() | cr.isna()).values.astype("float32")
    # desaparecidas: ultima barra antes del final del tramo (-5 dias); al dia siguiente caen CAIDA_DESLISTADA en la sensibilidad
    ctx.R0s = ctx.R0.copy()
    ult = np.where(ca.notna().values.any(axis=0), T - 1 - np.argmax(ca.notna().values[::-1], axis=0), -1)
    desap = np.where((ult >= 0) & (ult < T - 5))[0]
    ctx.R0s[ult[desap] + 1, desap] = CAIDA_DESLISTADA
    ctx.semana = np.array([d.isocalendar()[0] * 100 + d.isocalendar()[1] for d in fechas])
    prev_uni = Uprev.values
    sin_precio_uni = float((prev_uni & ctx.NAN.astype(bool)).sum() / max(prev_uni.sum(), 1) * 100)
    sen = senales(ca, oa, vr, dv20, R, mkt, inval)
    resultados, series = {}, {}
    for h in HORIZONTES:
        for nom in SENALES + CONTROLES:
            r = celda(sen[nom], ctx, h, args, permutar=nom in SENALES, rng=rng)
            resultados[f"{nom}|h{h}"] = r["res"]
            series[f"{nom}|h{h}"] = r["serie"]
    # canario y controles al azar por horizonte
    canario, azar = {}, {}
    for h in HORIZONTES:
        c = celda(fuga(ca, h, inval), ctx, h, args, permutar=False)["res"]["c10"]["largo_corto"]
        canario[f"h{h}"] = {"t_min": c["t_min"], "media_diaria_pb": c["media_diaria_pb"],
                            "detectado": bool(c["t_min"] is not None and c["t_min"] > 5 and c["media_diaria_pb"] > 0)}
        ts = []
        for _ in range(args.controles_azar):
            z = pd.DataFrame(rng.standard_normal(ca.shape).astype("float32"), index=ca.index, columns=ca.columns)
            ts.append(celda(z, ctx, h, args, permutar=False)["res"]["c10"]["largo_corto"]["t_min"])
        ts = [x for x in ts if x is not None]
        azar[f"h{h}"] = {"n": len(ts), "t_max": float(max(ts)) if ts else None, "t_media": float(np.mean(ts)) if ts else None,
                         "frac_t_sobre_1_96": float(np.mean(np.array(ts) > 1.96)) if ts else None}
    canario_ok = all(v["detectado"] for v in canario.values())
    # correcciones sobre las M = 16 celdas
    claves = [f"{n}|h{h}" for h in HORIZONTES for n in SENALES]
    M = len(claves)
    ts = {k: resultados[k]["c10"]["largo_corto"]["t_min"] for k in claves}
    medidas = [k for k in claves if not resultados[k]["no_medida"]]
    p = {k: p_una_cola(ts[k]) if k in medidas else 1.0 for k in claves}        # no medida: p = 1 dentro de M = 16 (M no cambia)
    orden = sorted(claves, key=lambda k: p[k])
    kmax = max([i + 1 for i, k in enumerate(orden) if p[k] <= (i + 1) / M * Q_BH], default=0)
    bh = {k: (i + 1) <= kmax for i, k in enumerate(orden)}
    srs = [float(np.mean(series[k]) / np.std(series[k], ddof=1)) if np.std(series[k]) > 0 else 0.0 for k in medidas]
    var_sr_cruz = float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0
    candidatas = []
    pot_previa = potencia_previa(DIAS_TRAMO_HABILES)
    for k in claves:
        h = int(k.split("|h")[1])
        if k not in medidas:                                  # sin datos suficientes: ni p, ni BH, ni permutacion, ni DSR
            r = resultados[k]
            r["p_una_cola"], r["bh_q010"], r["dsr_M16"], r["dsr_M_acumulado"], r["sr0_M16"], r["sr0_M_acum"] = (None,) * 6
            r["dsr_M16_varianza_cruzada_informativo"] = None
            r["potencia_previa"], r["no_concluyente"] = pot_previa[k], True
            r["candidata"], r["razones_no_candidata"] = False, ["no medida"]
            continue
        var_nula = h / max(len(series[k]), 1)                  # varianza del SR bajo la nula = 1/T_eff (la que decide)
        d_m, sr0 = dsr(series[k], M, h, var_nula)
        d_acum, sr0a = dsr(series[k], max(args.m_acum, M), h, var_nula)
        d_cruz, _ = dsr(series[k], M, h, max(var_sr_cruz, var_nula))   # informativo: varianza entre las 16 celdas (Bailey-Lopez de Prado)
        r = resultados[k]
        razones = []
        razones.extend(motivos_cob)
        if r["pct_sin_precio"] > UMBRAL_SIN_PRECIO * 100:
            razones.append("sin precio > 2 %")
        if not bh[k]:
            razones.append("no pasa BH")
        if r.get("p_permutacion", 1) > 0.05:
            razones.append("permutacion > 0,05")
        if d_m is None or d_m < 0.95 or (d_acum is None or d_acum < 0.95):
            razones.append("DSR(M=16 o M acumulado) < 0,95")
        if r["c20"]["largo_corto"]["alfa_anual_pct"] <= 0:
            razones.append("alfa <= 0 con coste 20 pb")
        if azar[f"h{h}"]["t_max"] is not None and ts[k] <= azar[f"h{h}"]["t_max"]:
            razones.append("no supera la t maxima de los controles al azar")
        if not canario_ok:
            razones.append("canario no detectado: run no valido")
        r["p_una_cola"], r["bh_q010"] = p[k], bh[k]
        r["dsr_M16"], r["dsr_M_acumulado"], r["sr0_M16"], r["sr0_M_acum"] = d_m, d_acum, sr0, sr0a
        r["dsr_M16_varianza_cruzada_informativo"] = d_cruz
        r["potencia_previa"] = pot_previa[k]
        r["no_concluyente"] = pot_previa[k]["no_concluyente"]
        r["candidata"], r["razones_no_candidata"] = not razones, razones
        if not razones:
            candidatas.append(k)
    return {"fechas": fechas, "keep": keep, "resultados": resultados, "canario": canario, "azar": azar, "candidatas": candidatas,
            "cobertura": {**cob, "pct_sin_precio_universo": sin_precio_uni, "solo_supervivientes": solo_sup,
                          "desaparecidas_en_sensibilidad": int(len(desap))},
            "M": M, "canario_ok": canario_ok, "saltos": saltos}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sintetico", action="store_true")
    ap.add_argument("--m-acum", type=int, default=60, help="M acumulado (N_ACUMULADO.md, Alpaca)")
    ap.add_argument("--efecto", type=float, default=0.0, help="solo sintetico: deriva por accion inyectada")
    ap.add_argument("--n-sint", type=int, default=150)
    ap.add_argument("--permutaciones", type=int, default=None)
    ap.add_argument("--controles-azar", type=int, default=None)
    ap.add_argument("--min-nombres", type=int, default=None)
    args = ap.parse_args(argv)
    args.permutaciones = args.permutaciones or (30 if args.sintetico else 200)
    args.controles_azar = args.controles_azar or (6 if args.sintetico else 20)
    args.min_nombres = args.min_nombres or (30 if args.sintetico else 100)
    r = correr(args)
    if "parada" in r:                  # sin resultados: solo el manifiesto de cobertura y el motivo
        cuerpo = json.dumps({"PARADA": r["parada"], "manifiesto": {"sha_codigo": sha_codigo(), "script_sha256": hashlib.sha256(
            open(os.path.abspath(__file__), "rb").read()).hexdigest(), "tramo": [str(TRAMO_INI.date()), str(TRAMO_FIN.date())],
            "cobertura": r["cobertura"], "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}}, indent=1, default=float)
        print(cuerpo)
        if not args.sintetico:
            out = os.path.join(ROOT, "results", "f4")
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, f"f4_barrido_{os.environ.get('GITHUB_RUN_ID', 'local')}_PARADA.json"), "x", encoding="utf-8") as f:
                f.write(cuerpo)
        return r
    fechas = r["fechas"]
    run_id = "sintetico" if args.sintetico else os.environ.get("GITHUB_RUN_ID", "local")
    man = {"tipo": "DATOS INVENTADOS" if args.sintetico else "EXPLORACION F4 (barras diarias de Alpaca, sip, 2016-01-04..2018-10-31); NO es resultado",
           "run": run_id, "sha_codigo": sha_codigo(), "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "rango_datos": [str(fechas.min().date()), str(fechas.max().date())], "tramo": [str(TRAMO_INI.date()), str(TRAMO_FIN.date())],
           "semilla": SEMILLA, "costes_por_lado": {"base": COSTE, "estres": COSTE_ESTRES}, "M": r["M"], "M_acumulado": max(args.m_acum, r["M"]),
           "q_bh": Q_BH, "permutaciones": args.permutaciones, "controles_azar": args.controles_azar,
           "universo": {"precio_sin_ajustar_min": MIN_PRECIO, "dolares_medios_20d_min": MIN_DOLARES, "min_nombres_por_fecha": args.min_nombres},
           "citadas_cerradas": ["A-REV10", "A-REV-VOLBAJO", "A-HUECO-NOTICIA", "A-TUG"], "controles_fuera_de_M": list(CONTROLES),
           "cobertura": r["cobertura"], "rentabilidad_invalida_sobre": RENT_INVALIDA, "rentabilidades_sobre_100pct": r["saltos"],
           "potencia_previa_16_celdas": potencia_previa(DIAS_TRAMO_HABILES),
           "potencia_nota": "formula de tools/potencia.py; efecto 0,5 %/21 d y sd 4 %/21 d escalados al horizonte; potencia < 0,5 = celda NO CONCLUYENTE (un negativo no vale)", "sesgos_declarados": [
               "retorno NaN = 0 (deslistada pierde su caida final; sensibilidad -30 % el dia que desaparece, solo pata larga, informativa)",
               "ETF excluidos: activas por bolsa (solo NYSE/NASDAQ/AMEX) y por nombre; inactivas solo por nombre (entran OTC o sin bolsa si tienen barras); conteos en cobertura.filtro_etf",
               "entrada al cierre de s+1 (un dia despues de la senal), primer retorno el de s+2", "sin coste de prestamo del corto", "ETF no listados por nombre pueden colarse (control: lista de ETF conocidos; si aparece uno, el script PARA)",
               "lista de activos de hoy", "DSR con T efectivo = dias / h", "t = minimo de semanal y bloques de max(5,h) dias"],
           "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if r["cobertura"]["solo_supervivientes"]:
        man["AVISO"] = "SOLO SUPERVIVIENTES: todas las celdas son NO candidatas"
    cuerpo = json.dumps({"manifiesto": man, "canario": r["canario"], "controles_azar": r["azar"], "candidatas": r["candidatas"],
                         "resultados": r["resultados"]}, indent=1, default=float)
    print(cuerpo)
    if not args.sintetico:
        out = os.path.join(ROOT, "results", "f4")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"f4_barrido_{run_id}.json"), "x", encoding="utf-8") as f:
            f.write(cuerpo)
    return r


def ejecutar(argv=None):
    """El log de Actions es publico: ningun valor por accion en stderr. Sin warnings y, si algo falla, solo el tipo de error y el sitio."""
    warnings.simplefilter("ignore")
    try:
        main(argv)
    except Exception as ex:
        for f in traceback.extract_tb(ex.__traceback__):
            print(f"  {os.path.basename(f.filename)}:{f.lineno} {f.name}", file=sys.stderr)
        estado = getattr(ex, "status", None)
        print(f"ERROR: {type(ex).__name__}" + (f" HTTP {int(estado)}" if estado else ""), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    ejecutar()
