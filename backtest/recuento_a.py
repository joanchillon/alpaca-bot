"""Recuento agregado sobre una lista fija de casos. No es una estrategia ni envia ordenes.
Salida SOLO AGREGADA: nada por valor, ni en el log ni en archivos; los errores se cuentan sin nombrar el valor. No escribe en ~/.btcache.
Uso local sin red: python recuento_a.py --autotest
Caso: (ticker, dia 0, dia 1, dia 2, dia 3 o None, minimo, final, estado 1/0/-1, fraccion, sesiones). Todo sale de documentos publicos de la SEC."""
import json, math, os, sys, time
CASOS = [
    ('RUM', '2025-01-03', '2025-01-06', '2025-01-07', '2025-02-06', 7.5, 7.5, 1, 1.0, 19),
    ('WEX', '2025-02-26', '2025-02-27', '2025-02-28', '2025-03-27', 148.0, 154.0, 1, 1.0, 18),
    ('SQFT', '2025-04-07', '2025-04-08', '2025-04-09', '2025-05-08', 0.68, 0.68, 1, 1.0, 18),
    ('IZEA', '2025-05-15', '2025-05-16', '2025-05-19', '2025-06-18', 2.3, 2.8, 1, 1.0, 20),
    ('TORO', '2025-07-09', '2025-07-10', '2025-07-11', '2025-08-12', 2.75, 2.75, 1, 1.0, 20),
    ('JEQ', '2025-08-01', '2025-08-04', '2025-08-05', '2025-09-04', None, 8.04, 1, 0.6363, 20),
    ('ANEB', '2025-12-19', '2025-12-22', '2025-12-23', '2026-01-28', 3.5, 3.5, 1, 1.0, 22),
    ('YEXT', '2026-02-09', '2026-02-10', '2026-02-11', '2026-03-20', 5.75, 5.75, 1, 1.0, 21),
    ('WIX', '2026-03-05', '2026-03-06', '2026-03-09', '2026-04-06', 80.0, 92.0, 1, 1.0, 18),
    ('SCHL', '2026-03-20', '2026-03-23', '2026-03-24', '2026-04-22', 36.0, 40.0, 1, 1.0, 19),
    ('RBNE', '2026-03-24', '2026-03-25', '2026-03-26', '2026-04-28', 3.0, 3.0, 1, 1.0, 20),
    ('EXFY', '2026-05-12', '2026-05-13', '2026-05-14', '2026-06-12', 0.98, 1.2, 1, 1.0, 19),
    ('HTT', '2026-05-22', '2026-05-26', '2026-05-27', '2026-06-26', 2.8, 3.2, 1, 1.0, 20),
    ('OPTU', '2026-05-29', '2026-06-01', '2026-06-02', '2026-07-02', 2.5, 2.5, 1, 1.0, 20),
    ('ABUS', '2026-08-21', '2026-08-24', '2026-08-25', '2026-10-01', 5.0, 5.0, 1, 1.0, 25),
    ('UTMD', '2026-09-23', '2026-09-24', '2026-09-25', '2026-10-30', 75.0, 75.0, 1, 1.0, 9),
    ('MYPS', '2026-11-11', '2026-11-12', '2026-11-13', '2026-12-14', 4.3, 5.5, 1, 1.0, 19),
    ('SEER', '2026-11-27', '2026-11-30', '2026-12-01', None, 2.05, None, 0, 1.0, 20),
]
N, SPREAD, ANIOS, TOPE, CORTE = 99, 0.002, 2, 2000.0, 6


decena = lambda x: None if x is None else int(round(x / 10.0)) * 10     # cifras que dependen de un solo caso


def barra(tk, dia):
    """(apertura, cierre) sin ajustar, SIP, con el simbolo vigente ese dia. None si no hay barra."""
    import requests
    h = {'APCA-API-KEY-ID': os.environ['ALPACA_KEY_ID'], 'APCA-API-SECRET-KEY': os.environ['ALPACA_SECRET_KEY']}
    for k in range(4):
        try:
            r = requests.get('https://data.alpaca.markets/v2/stocks/bars', headers=h, timeout=30,
                             params=dict(symbols=tk, timeframe='1Day', start=dia, end=dia, adjustment='raw', feed='sip', asof=dia, limit=5))
            if r.status_code == 200:
                b = [x for x in (r.json().get('bars') or {}).get(tk, []) if x['t'][:10] == dia]
                return (float(b[0]['o']), float(b[0]['c'])) if b else None
        except Exception:
            pass
        time.sleep(2 * (k + 1))
    return None


def ganancia(c, entrada, tras, fee, s=SPREAD):
    """Devuelve (coste, cumple la regla de compra, ganancia o None)."""
    pmin, pfin, estado, frac = c[5], c[6], c[7], c[8]
    if entrada is None:
        return None
    coste = N * entrada * (1 + s)
    regla = pmin is not None and N * pmin > coste + fee
    k = 0 if estado == -1 else N if frac >= 1 else math.floor(N * frac)
    if estado == 0 or (k < N and tras is None):
        return coste, regla, None
    return coste, regla, k * (pfin or 0) + (N - k) * (tras or 0) * (1 - s) - coste - fee


def agregar(filas, fee, s=SPREAD, todas=False):
    """filas: (caso, entrada, tras). Solo totales."""
    v = [(c, ganancia(c, e, t, fee, s)) for c, e, t in filas]
    ok = [x for c, x in v if x and (x[1] or todas) and c[9] >= 3 and x[0] <= TOPE]
    g = sorted(x[2] for x in ok if x[2] is not None)
    sin_dato = sum(x is None for _, x in v); sin_fin = sum(x[2] is None for x in ok)
    n = sum(y > 100 for y in g)
    return dict(compradas=len(ok), mas_de_100=n, total_anio=round(sum(g) / ANIOS, 1), sin_la_mejor_anio=decena(sum(g[:-1]) / ANIOS), peor_caso=decena(g[0]) if g else None,
                pierden=sum(y < 0 for y in g), capital_mediano=decena(sorted(x[0] for x in ok)[len(ok) // 2]) if ok else None, sin_precio=sin_dato, sin_desenlace=sin_fin, cuestan_mas_de_2000=sum(1 for _, x in v if x and x[0] > TOPE),
                corte='cerrada' if n + sin_dato + sin_fin < CORTE or sum(g) <= 0 else 'depende de los huecos' if n < CORTE else 'posible')


def informe(datos):
    """datos: (caso, {previo, entrada, siguiente, tras}) con barras (apertura, cierre) o None."""
    ce = lambda b: b and b[1]; ap = lambda b: b and b[0]
    F = {'principal_cierre_posterior': lambda d: ce(d['entrada']), 'sens_apertura_dia_siguiente': lambda d: ap(d['siguiente']), 'sens_cierre_dia_siguiente': lambda d: ce(d['siguiente'])}
    R = {n: {f'comision_{fee}': agregar([(c, f(d), ce(d['tras'])) for c, d in datos], fee) for fee in (100, 0)} for n, f in F.items()}
    base = [(c, ce(d['entrada']), ce(d['tras'])) for c, d in datos]
    R['info_spread_1pct'] = {f'comision_{fee}': agregar(base, fee, 0.01) for fee in (100, 0)}
    R['info_comprar_todas'] = {f'comision_{fee}': agregar(base, fee, todas=True) for fee in (100, 0)}
    raz = [ce(d['previo']) / (c[5] if c[5] is not None else c[6]) for c, d in datos if d['previo']]
    R['control_escala'] = dict(casos=len(datos), dentro=sum(.2 <= x <= 1.3 for x in raz), vale=sum(.2 <= x <= 1.3 for x in raz) >= 16)
    sub = [ce(d['entrada']) / ce(d['previo']) - 1 for _, d in datos if d['entrada'] and d['previo']]
    R['control_bajan_tras_anuncio'] = dict(con_dato=len(sub), bajan=sum(x < 0 for x in sub))
    R['casos'] = len(datos)
    return R


def autotest():
    c = ('X', '', '', '', '', 3.0, 3.0, 1, 1.0, 20); d = dict(previo=(1., 1.), entrada=(1., 1.), siguiente=(1.2, 1.3), tras=(.5, .5))
    assert abs(ganancia(c, 1., .5, 100)[2] - (297 - 99.198 - 100)) < 1e-9
    can = c[:7] + (-1,) + c[8:]; assert abs(ganancia(can, 1., .5, 0)[2] - (99 * .5 * .998 - 99.198)) < 1e-9
    med = c[:8] + (.5,) + c[9:]; assert abs(ganancia(med, 1., .5, 0)[2] - (147 + 50 * .5 * .998 - 99.198)) < 1e-9
    assert ganancia(c[:7] + (0,) + c[8:], 1., .5, 0)[2] is None and not ganancia(c[:5] + (None,) + c[6:], 1., .5, 0)[1]
    r = informe([(c, d)] * 6 + [(can, d)]); p = r['principal_cierre_posterior']
    assert p['comision_0']['corte'] == 'posible' and p['comision_0']['mas_de_100'] == 6 and p['comision_100']['mas_de_100'] == 0 and p['comision_100']['corte'] == 'cerrada'
    assert p['comision_0']['pierden'] == 1 and p['comision_0']['peor_caso'] == -50 and decena(99 * .5 * .998 - 99.198) == -50
    assert abs(r['sens_apertura_dia_siguiente']['comision_0']['total_anio'] - round((6 * (297 - 99 * 1.2 * 1.002) + 99 * .5 * .998 - 99 * 1.2 * 1.002) / 2, 1)) < .11
    assert r['control_escala'] == dict(casos=7, dentro=7, vale=False)
    z = informe([(c, dict(previo=None, entrada=None, siguiente=None, tras=None))] * 6); assert z['principal_cierre_posterior']['comision_0']['corte'] == 'cerrada' or z['principal_cierre_posterior']['comision_0']['sin_precio'] == 6
    assert len({x[0] for x in CASOS}) == len(CASOS) == 18 or not CASOS
    s = json.dumps(r); assert not any(f'"{x[0]}"' in s for x in CASOS); print('autotest OK')


def main():
    if '--autotest' in sys.argv:
        return autotest()
    datos = []
    for c in CASOS:
        datos.append((c, {n: barra(c[0], f) if f else None for n, f in zip(('previo', 'entrada', 'siguiente', 'tras'), c[1:5])})); time.sleep(.3)
    r = informe(datos); r['tipo'] = 'RECUENTO con precios reales, 2024-12..2026-11; no suma a N'; r['sha'] = os.environ.get('GITHUB_SHA')
    out = os.environ.get('BT_OUT') or 'results/recuento_a'; os.makedirs(out, exist_ok=True)
    json.dump(r, open(os.path.join(out, 'agregado.json'), 'w'), indent=1); print(json.dumps(r, indent=1))


if __name__ == '__main__':
    main()
