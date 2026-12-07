"""
Segunda cola del Alpaca tester del 7 dic en un solo run de lab.yml (una sola aprobación), por orden:
1. A-TA fase B (rev16_ta_oos), OOS de R2. Repetición del run 47916433603, que se cortó por un error de código
   (np.array_split devuelve ndarray: `.values` no existe) ANTES de escribir o imprimir ninguna cifra: el OOS sigue sin verse.
   Arreglo de una línea (np.asarray); el resto del script es idéntico.
2. A-INV (rev16_day_inv), registro v1 7486ec4d + v2 7754d713.
3. A-FZ fase A (rev16_fz_faseA), con el coste congelado de A-COST (cost_momo_47916433603.json, COSTE_SHA fijado).
Cada parte escribe sus propios resultados; si una falla, las demás se ejecutan y el run termina con error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rev16_day_inv as INV  # noqa: E402
import rev16_fz_faseA as FZ  # noqa: E402
import rev16_ta_oos as TA  # noqa: E402

if __name__ == "__main__":
    fallos = 0
    for nombre, f in (("A-TA OOS", TA.main), ("A-INV", INV.main), ("A-FZ fase A", FZ.main)):
        print(f"=== {nombre} ===", flush=True)
        try:
            f()
        except BaseException:  # noqa: BLE001  (incluye sys.exit de 'ya existe')
            traceback.print_exc()
            fallos += 1
    sys.exit(1 if fallos else 0)
