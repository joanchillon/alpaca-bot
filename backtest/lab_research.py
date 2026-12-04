"""Runs the research labs one after another (the lab workflow runs one script at a time).
Usage: python backtest/lab_research.py [13 14 15 12]"""
import importlib
import sys
import time
import traceback

NAMES = {"12": "lab12_pead", "13": "lab13_sector", "14": "lab14_tsmom", "15": "lab15_pairs", "16": "lab16_idle_cash",
         "17": "lab17_crypto_diag", "18": "lab18_swing"}

if __name__ == "__main__":
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    for k in (sys.argv[1:] or ["13", "14", "15", "12"]):
        t0 = time.time()
        print(f"===== {NAMES[k]}", flush=True)
        try:
            importlib.import_module(NAMES[k]).main()
        except Exception:
            traceback.print_exc()
        print(f"===== {NAMES[k]} done in {time.time() - t0:.0f}s", flush=True)
