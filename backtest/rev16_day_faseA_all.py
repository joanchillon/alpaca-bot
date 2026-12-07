"""
A-DAY fase A completa en un solo run de lab.yml (registro: un run para la fase A): F3/F4 y después F1/F2.
Si una parte falla, la otra se ejecuta igualmente y el run termina con error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rev16_day_faseA as A  # noqa: E402
import rev16_day_faseA_f12 as B  # noqa: E402

if __name__ == "__main__":
    fallos = 0
    for nombre, f in (("F3/F4", A.main), ("F1/F2", B.main)):
        print(f"=== {nombre} ===", flush=True)
        try:
            f()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            fallos += 1
    sys.exit(1 if fallos else 0)
