# Lab 11: deciding at 15:25 instead of the close (2019 on)

5 minute data: 110 of 110 stocks; days with a 15:25 bar: median 99%, lowest 95%. Days without one use the close in both runs.

| strategy | version | CAGR | worst drop | Sharpe | trades |
|---|---|---|---|---|---|
| Daily dips | signal and fill at the close (backtests) | 9.3% | -12.8% | 0.85 | 1703 |
| Daily dips | signal and fill at 15:25 (live) | 8.4% | -12.9% | 0.77 | 1763 |
| Swing (live rules) | signal and fill at the close (backtests) | 12.8% | -26.8% | 0.77 | 483 |
| Swing (live rules) | signal and fill at 15:25 (live) | 12.1% | -28.4% | 0.72 | 493 |
