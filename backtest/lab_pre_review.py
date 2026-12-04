"""Runs the pre review research labs 17 (crypto check) and 18 (swing stability). Research only."""
import runpy
import sys
import traceback

if __name__ == "__main__":
    sys.argv = [sys.argv[0], "17", "18"]
    try:
        runpy.run_path(__file__.replace("lab_pre_review.py", "lab_research.py"), run_name="__main__")
    except Exception:
        traceback.print_exc()
