"""
BUG-A3 alcance 2 (Alpaca tester): repetición de las fases de ajuste cerradas, con las medias sesiones bien cortadas.
A-DAY fase A (F1-F4), A-INV y A-FZ fase A, en un solo run de lab.yml. A-ORB va aparte (rev16_orb.py).
No es una hipótesis nueva: mismos registros, parámetros y puertas; solo se compara signo y puerta con el run anterior.
Cada parte escribe sus propios resultados; si una falla, las demás se ejecutan y el run termina con error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rev16_day_faseA as DAY34  # noqa: E402
import rev16_day_faseA_f12 as DAY12  # noqa: E402
import rev16_day_inv as INV  # noqa: E402
import rev16_fz_faseA as FZ  # noqa: E402

if __name__ == "__main__":
    fallos = 0
    for nombre, f in (("A-DAY F3/F4", DAY34.main), ("A-DAY F1/F2", DAY12.main), ("A-INV", INV.main),
                      ("A-FZ fase A", FZ.main)):
        print(f"=== {nombre} ===", flush=True)
        try:
            f()
        except BaseException:  # noqa: BLE001  (incluye sys.exit de 'ya existe')
            traceback.print_exc()
            fallos += 1
    sys.exit(1 if fallos else 0)
