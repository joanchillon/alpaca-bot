"""Bootstrap por bloques del Sharpe y de la caída máxima (protocolo v1.4 §6 ter (4)): IC del 90%."""
import math

import numpy as np


def boot_sharpe_dd(r, block, reps=2000, seed=7):
    x = np.asarray(r, float)
    x = x[~np.isnan(x)]
    n = len(x)
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(n / block))
    sh, dd = np.empty(reps), np.empty(reps)
    for b in range(reps):
        st = rng.integers(0, n - block + 1, nb)
        y = np.concatenate([x[s:s + block] for s in st])[:n]
        sh[b] = y.mean() / y.std() * math.sqrt(252) if y.std() > 0 else 0.0
        eq = np.cumprod(1 + y)
        dd[b] = (eq / np.maximum.accumulate(eq) - 1).min()
    q = lambda a: [float(np.quantile(a, 0.05)), float(np.quantile(a, 0.95))]  # noqa: E731
    return {"bloque_dias": block, "sharpe_ic90": q(sh), "caida_max_ic90": q(dd)}
