"""A-RELAMPAGO 1b desglose: SOLO RECUENTO (Validador 2, 16 dic). Donde estan las bajas elegibles del S&P 1500 en /v2/assets.
Elegibles = las de relampago_cobertura.py. Por periodo: en /assets crudo como inactivas / solo activas / en ninguna (por ticker);
de las presentes, que regla de filtrar_activos las quita; y, por nombre, cuantas aparecen con otro simbolo. Salida solo agregada.
Decision fijada antes: >= 90 % como inactivas en crudo -> el fallo es nuestro filtro; si no, el arreglo S&P 1500 no vale."""
import json
import os
import re
from collections import Counter

from data import with_backoff   # primero: data.py pone la raiz del repo en sys.path
from alpaca_api import DATA, Alpaca, AlpacaError
from f4_barrido import filtrar_activos
from relampago_cobertura import LISTA, MOTIVOS, PERIODOS, PUERTA, leer_lista, mirar, pedir, umbral_sesion

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(__file__), "..", "results", "relampago_bajas_desglose"))
RELLENO = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "COMPANIES", "PLC", "LTD", "LIMITED", "HOLDINGS", "HOLDING",
           "GROUP", "THE", "SA", "NV", "AG", "LLC", "LP", "CLASS", "COMMON", "STOCK", "SHARES", "ORDINARY", "NEW", "DE"}


def clave(nombre):
    """Las dos primeras palabras significativas del nombre."""
    t = [w for w in re.sub(r"[^A-Z0-9 ]", " ", str(nombre or "").upper().replace("&", " AND ")).split() if w not in RELLENO]
    return tuple(t[:2])


def regla(reg, estado):
    """Que regla de filtrar_activos quita este registro ('queda' si ninguna)."""
    keep, c, _ = filtrar_activos([reg], estado)
    if keep:
        return "queda"
    if c["por_bolsa"]:
        return "bolsa"
    if c["sin_nombre_fuera"]:
        return "sin_nombre"
    if c["por_nombre_ademas"]:
        return "nombre_solo_trust_fund" if c["caen_solo_por_trust_fund"] else "nombre_palabra"
    return "simbolo_no_alfabetico"


def desglosar(elegibles, nombres, crudo):
    """elegibles: tickers; nombres: ticker -> nombre de la lista; crudo: {'active': [...], 'inactive': [...]}."""
    por_sym = {e: {} for e in crudo}
    por_nombre = {e: {} for e in crudo}
    for e, lst in crudo.items():
        for a in lst:
            por_sym[e].setdefault(a.get("symbol"), []).append(a)
            k = clave(a.get("name"))
            if k:
                por_nombre[e].setdefault(k, []).append(a)
    donde, reglas, otro = Counter(), Counter(), Counter()
    for s in elegibles:
        estado = "inactive" if s in por_sym["inactive"] else "active" if s in por_sym["active"] else None
        donde[{"inactive": "inactivas", "active": "solo_activas", None: "en_ninguna"}[estado]] += 1
        if estado:
            rs = [regla(a, estado) for a in por_sym[estado][s]]
            reglas[f"{'inactivas' if estado == 'inactive' else 'activas'}:{'queda' if 'queda' in rs else rs[0]}"] += 1
        if estado != "inactive":
            k = clave(nombres.get(s))
            otros = [a for a in por_nombre["inactive"].get(k, []) if a.get("symbol") != s] if k else []
            if otros:
                sym = str(otros[0].get("symbol"))
                otro["inactiva_con_sufijo" if sym.startswith(s) else "inactiva_con_otro_simbolo"] += 1
                otro["regla:" + regla(otros[0], "inactive")] += 1
            else:
                otro["sin_rastro_por_nombre"] += 1
    n = len(elegibles)
    pct = lambda k: round(100 * k / n, 1) if n else None
    return {"elegibles": n, "donde": dict(donde), "inactivas_pct": pct(donde["inactivas"]), "reglas": dict(reglas),
            "por_nombre_las_que_no_estan_como_inactivas": dict(otro)}


def decidir(pcts):
    if all(p is not None and p >= PUERTA for p in pcts):
        return "el crudo las tiene: corregir el filtro y recontar"
    return "el crudo no las tiene: el arreglo S&P 1500 no vale"


def main():
    api = Alpaca(feed="sip")
    crudo = {e: api._req("GET", f"{api.base}/v2/assets", params={"status": e, "asset_class": "us_equity"}) for e in ("active", "inactive")}
    assert crudo["inactive"], "sin lista de inactivas"
    import csv
    with open(LISTA, encoding="utf-8-sig", newline="") as f:
        nombres = {r["ticker"].strip(): r["nombre"] for r in csv.DictReader(f) if r["motivo"] in MOTIVOS}
    sesiones = [f for f, _, _ in pedir(api, "SPY", "1Day", "2016-01-04", "2026-12-15T00:00:00Z", None, 10000)]
    res = {"codigo": os.environ.get("GITHUB_SHA"), "assets_crudo": {e: len(v) for e, v in crudo.items()}, "periodos": {}}
    for nombre, (ini, fin) in PERIODOS.items():
        elegibles = []
        for sym, salida in leer_lista(LISTA, ini, fin):
            m = mirar(api, sym, salida, umbral_sesion(sesiones, salida))
            e = [m["sin_asof"][0], m["con_asof"][0]]
            if True in e or e == [None, None]:
                elegibles.append(sym)
        res["periodos"][nombre] = desglosar(elegibles, nombres, crudo)
        print(nombre, "hecho", flush=True)
    res["decision"] = decidir([p["inactivas_pct"] for p in res["periodos"].values()])
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "desglose.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    try:
        main()
    except AlpacaError as e:                                  # sin el cuerpo del error: el log es publico
        raise SystemExit(f"Alpaca HTTP {e.status}") from None
