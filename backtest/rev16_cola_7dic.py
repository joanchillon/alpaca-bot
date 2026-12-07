"""
Cola del Alpaca tester del 7 dic en un solo run de lab.yml (una sola aprobación), por orden de prioridad:
1. A-TA fase B (rev16_ta_oos), OOS de R2. Va primero porque carga las barras de 5 min desde 2016 en la caché
   (la caché solo crece hacia delante; momo pediría desde 2019).
2. A-COST (rev16_cost_momo), dato de coste para la decisión de momo del 16 dic.
3. A-DAY fase A completa (rev16_day_faseA: F3/F4; rev16_day_faseA_f12: F1/F2).
Cada parte escribe sus propios resultados; si una falla, las demás se ejecutan y el run termina con error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rev16_cost_momo as COST  # noqa: E402
import rev16_day_faseA as DAY34  # noqa: E402
import rev16_day_faseA_f12 as DAY12  # noqa: E402
import rev16_ta_oos as TA  # noqa: E402

if __name__ == "__main__":
    fallos = 0
    for nombre, f in (("A-TA OOS", TA.main), ("A-COST", COST.main), ("A-DAY F3/F4", DAY34.main), ("A-DAY F1/F2", DAY12.main)):
        print(f"=== {nombre} ===", flush=True)
        try:
            f()
        except BaseException:  # noqa: BLE001  (incluye sys.exit de 'ya existe')
            traceback.print_exc()
            fallos += 1
    sys.exit(1 if fallos else 0)
