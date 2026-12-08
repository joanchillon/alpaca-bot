"""
Cola del Alpaca tester del 8 dic (BUG-A2) en un solo run de lab.yml (una sola aprobación), por orden:
1. Auditoría de la caché (rev16_cache_audit), sin API, ANTES de que nada amplíe la caché.
2. A-FZ fase A repetida entera 2016-01-04 → 2022-12-30 (rev16_fz_faseA, sin cambios) con data.py arreglado (a34ac53).
   2019–2022 es semi-visto; el OOS sigue cerrado en el código.
3. A-TA R2 OOS con la serie corregida, SOLO para la ficha de impacto: no decide (CERRADO, no demostrado).
Cada parte escribe sus propios resultados; si una falla, las demás se ejecutan y el run termina con error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rev16_cache_audit as AUD  # noqa: E402
import rev16_fz_faseA as FZ  # noqa: E402
import rev16_ta_oos as TA  # noqa: E402

if __name__ == "__main__":
    fallos = 0
    for nombre, f in (("auditoría de caché", AUD.main), ("A-FZ fase A (repetida)", FZ.main),
                      ("A-TA OOS (solo impacto)", TA.main)):
        print(f"=== {nombre} ===", flush=True)
        try:
            f()
        except BaseException:  # noqa: BLE001  (incluye sys.exit de 'ya existe')
            traceback.print_exc()
            fallos += 1
    sys.exit(1 if fallos else 0)
