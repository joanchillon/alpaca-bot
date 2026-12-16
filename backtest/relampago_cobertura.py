"""A-RELAMPAGO paso 1b: SOLO RECUENTO de cobertura de deslistadas (Validador 2, 16 dic 2026).
Lista externa: ref/sp_bajas_2016_2026.csv (S&P 1500), bajas por compra_o_fusion, quiebra o baja_listado. Elegible: en su ultimo
anio, mediana del precio sin ajustar > 5 $ y volumen en dolares medio > 20 M$/dia (sin barras diarias = elegible sin dato, cuenta
como fallo). Por periodo: (a) % del ticker en los simbolos del recuento; (b) % con barra diaria Y de 1 min en las 5 sesiones
previas a la salida o despues, pidiendo sin asof y con asof = esa sesion.
Sin asof solo cuenta si su cierre en la ultima sesion comun con las de asof coincide (+-0,5 %): si no, es otro emisor con el
mismo ticker. (a) para la puerta cuenta solo el ticker en la lista de inactivas; en 2023-2026: (a) y (b sin asof) >= 90 %: el
recuento vale; (b con asof) >= 90 %: arreglo unico (lista externa y asof por dia); si no, no medible. 2016-2018 es control. Salida solo agregada: sin tickers ni precios."""
import csv
import json
import os
from datetime import date, datetime, timedelta

from data import with_backoff   # primero: data.py pone la raiz del repo en sys.path
from alpaca_api import DATA, Alpaca, AlpacaError
from f4_barrido import ETF_CONOCIDOS, filtrar_activos

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(__file__), "..", "results", "relampago_cobertura"))
LISTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ref", "sp_bajas_2016_2026.csv")
MOTIVOS = {"compra_o_fusion", "quiebra", "baja_listado"}
PERIODOS = {"2016-2018": ("2016-01-12", "2018-12-31"), "2023-2026": ("2023-01-01", "2026-11-30")}
MARGEN, PRECIO_MIN, DOLARES_MIN, PUERTA, TOLERANCIA = 5, 5.0, 20e6, 90.0, 0.005
VARIANTES = ("sin_asof", "con_asof")


def leer_lista(ruta, ini, fin):
    """Una fila por (ticker, fecha de salida) con motivo de baja real dentro del periodo."""
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        return sorted({(r["ticker"].strip(), r["fecha_salida"]) for r in csv.DictReader(f)
                       if r["motivo"] in MOTIVOS and ini <= r["fecha_salida"] <= fin})


def umbral_sesion(sesiones, salida):
    """La sesion que esta MARGEN sesiones antes de la salida."""
    previas = [s for s in sesiones if s < salida]
    return previas[-MARGEN]


def pedir(api, sym, tf, ini, fin, asof, limite):
    """Barras sin ajustar como [(fecha, cierre, volumen)]; [] si el simbolo no existe."""
    params = {"symbols": sym, "timeframe": tf, "start": ini, "end": fin, "feed": "sip", "adjustment": "raw", "limit": limite}
    if asof:
        params["asof"] = asof
    filas, token = [], None
    while True:
        if token:
            params["page_token"] = token
        try:
            page = with_backoff(lambda: api._req("GET", f"{DATA}/v2/stocks/bars", params=params))
        except AlpacaError as e:
            if e.status in (400, 404, 422):
                return []
            raise
        filas += [(x["t"][:10], x["c"], x["v"]) for x in (page.get("bars") or {}).get(sym, [])]
        token = page.get("next_page_token")
        if not token or limite == 1:
            return filas


def elegible(filas):
    """None sin barras; True/False segun precio y liquidez del ultimo anio."""
    if not filas:
        return None
    precios = sorted(c for _, c, _ in filas)
    dolares = sum(c * v for _, c, v in filas) / len(filas)
    return precios[len(precios) // 2] > PRECIO_MIN and dolares > DOLARES_MIN


def mismo_emisor(sin, con):
    """True si el cierre de la ultima sesion comun coincide (+-0,5 %); False si no coincide o no hay sesion comun."""
    a, b = {f: c for f, c, _ in sin}, {f: c for f, c, _ in con}
    comunes = set(a) & set(b)
    if not comunes:
        return False
    f = max(comunes)
    return abs(a[f] / b[f] - 1) <= TOLERANCIA


def mirar(api, sym, salida, umbral):
    """Por variante: (elegibilidad, diaria hasta el umbral, 1 min hasta el umbral)."""
    s = date.fromisoformat(salida)
    out, diarias = {}, {}
    for v in VARIANTES:
        asof = umbral if v == "con_asof" else None
        dia = pedir(api, sym, "1Day", (s - timedelta(days=365)).isoformat(), (s + timedelta(days=5)).isoformat(), asof, 10000)
        minuto = pedir(api, sym, "1Min", umbral + "T00:00:00Z", (s + timedelta(days=5)).isoformat() + "T23:59:00Z", asof, 1)
        diarias[v] = dia
        out[v] = (elegible(dia), any(f >= umbral for f, _, _ in dia), bool(minuto))
    out["no_coincide"] = bool(diarias["sin_asof"]) and not mismo_emisor(diarias["sin_asof"], diarias["con_asof"])
    if out["no_coincide"]:
        out["sin_asof"] = (None, False, False)
    return out


def resumir(casos, inactivas, activas):
    """casos: [(sym, mirar(...))]. Elegible = alguna variante lo marca True, o ninguna tiene barras (sin dato, cuenta como fallo)."""
    r = {"bajas_en_lista": len(casos)}
    vale, sin_dato = [], 0
    for sym, m in casos:
        e = [m[v][0] for v in VARIANTES]
        if True in e or e == [None, None]:
            vale.append((sym, m))
            sin_dato += e == [None, None]
    n = len(vale)
    pct = lambda k: round(100 * k / n, 1) if n else None
    r.update({"elegibles": n, "elegibles_sin_dato": sin_dato,
              "sin_asof_no_coincide": sum(m["no_coincide"] for _, m in casos),
              "a_en_inactivas_pct": pct(sum(s in inactivas for s, _ in vale)),
              "a_solo_en_activas_pct": pct(sum(s in activas and s not in inactivas for s, _ in vale))})
    for v in VARIANTES:
        r[f"b_{v}_pct"] = pct(sum(m[v][1] and m[v][2] for _, m in vale))
        r[f"b_{v}_solo_diaria_pct"] = pct(sum(m[v][1] for _, m in vale))
    return r


def decidir(r):
    """Puerta fijada por el Validador 2 antes del run, sobre 2023-2026."""
    ok = lambda k: r[k] is not None and r[k] >= PUERTA
    if ok("a_en_inactivas_pct") and ok("b_sin_asof_pct"):
        return "el recuento vale: explicar el 0,2 % antes de seguir"
    if ok("b_con_asof_pct"):
        return "arreglo unico: lista externa y asof por dia, recontar los mismos 60 dias"
    return "cerrar: no medible (el OOS no sirve en Alpaca)"


def main():
    api = Alpaca(feed="sip")
    listas = {e: filtrar_activos(api._req("GET", f"{api.base}/v2/assets", params={"status": e, "asset_class": "us_equity"}), e)[0]
              for e in ("active", "inactive")}
    activas, inactivas = listas["active"] - ETF_CONOCIDOS, listas["inactive"] - ETF_CONOCIDOS
    assert inactivas, "sin lista de inactivas"
    sesiones = [f for f, _, _ in pedir(api, "SPY", "1Day", "2016-01-04", date.today().isoformat() + "T00:00:00Z", None, 10000)]
    res = {"codigo": os.environ.get("GITHUB_SHA"), "simbolos": len(activas | inactivas), "cubre": "solo S&P 1500", "puerta_pct": PUERTA, "periodos": {}}
    for nombre, (ini, fin) in PERIODOS.items():
        casos = [(sym, mirar(api, sym, salida, umbral_sesion(sesiones, salida))) for sym, salida in leer_lista(LISTA, ini, fin)]
        res["periodos"][nombre] = resumir(casos, inactivas, activas)
        print(nombre, "hecho", flush=True)
    res["decision_2023_2026"] = decidir(res["periodos"]["2023-2026"])
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "cobertura.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    try:
        main()
    except AlpacaError as e:                                  # sin el cuerpo del error: el log es publico
        raise SystemExit(f"Alpaca HTTP {e.status}") from None
