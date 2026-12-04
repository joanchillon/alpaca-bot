# Lab 17: crypto reproducibility check (research only, read only)

Run 2026-12-04 22:25 UTC.

## 1. The bars themselves

| coin | copy | bars | first | last | missing hours (gaps) | longest gap (h) |
|---|---|---|---|---|---|---|
| BTC/USD | cache | 51864 | 2021-01-01 06:00 | 2026-12-02 19:00 | 14 | 8 |
| BTC/USD | fresh 1 | 51893 | 2021-01-01 06:00 | 2026-12-04 00:00 | 14 | 8 |
| BTC/USD | fresh 2 | 51893 | 2021-01-01 06:00 | 2026-12-04 00:00 | 14 | 8 |
| BTC/USD | cache file last written | 2026-12-02 19:34 UTC | | | | |
| ETH/USD | cache | 51862 | 2021-01-01 06:00 | 2026-12-02 19:00 | 16 | 8 |
| ETH/USD | fresh 1 | 51891 | 2021-01-01 06:00 | 2026-12-04 00:00 | 16 | 8 |
| ETH/USD | fresh 2 | 51891 | 2021-01-01 06:00 | 2026-12-04 00:00 | 16 | 8 |
| ETH/USD | cache file last written | 2026-12-02 19:34 UTC | | | | |
| SOL/USD | cache | 41782 | 2021-01-01 06:00 | 2026-12-02 19:00 | 10096 | 10013 |
| SOL/USD | fresh 1 | 41811 | 2021-01-01 06:00 | 2026-12-04 00:00 | 10096 | 10013 |
| SOL/USD | fresh 2 | 41811 | 2021-01-01 06:00 | 2026-12-04 00:00 | 10096 | 10013 |
| SOL/USD | cache file last written | 2026-12-02 19:34 UTC | | | | |

## 2. Do the copies agree on the same hours?

| coin | pair | common hours | hours only in first | hours only in second | hours with a different close | largest close difference | first differing hour |
|---|---|---|---|---|---|---|---|
| BTC/USD | cache vs fresh 1 | 51864 | 0 | 0 | 1 | 0.111% | 2026-12-02 19:00:00 |
| BTC/USD | fresh 1 vs fresh 2 | 51893 | 0 | 0 | 0 | 0.000% |  |
| ETH/USD | cache vs fresh 1 | 51862 | 0 | 0 | 1 | 0.042% | 2026-12-02 19:00:00 |
| ETH/USD | fresh 1 vs fresh 2 | 51891 | 0 | 0 | 0 | 0.000% |  |
| SOL/USD | cache vs fresh 1 | 41782 | 0 | 0 | 1 | 0.084% | 2026-12-02 19:00:00 |
| SOL/USD | fresh 1 vs fresh 2 | 41811 | 0 | 0 | 0 | 0.000% |  |

BTC/USD, cache vs fresh by year:

|    t |   only in cache |   only in fresh |   different close |
|-----:|----------------:|----------------:|------------------:|
| 2026 |               0 |              29 |                 1 |

ETH/USD, cache vs fresh by year:

|    t |   only in cache |   only in fresh |   different close |
|-----:|----------------:|----------------:|------------------:|
| 2026 |               0 |              29 |                 1 |

SOL/USD, cache vs fresh by year:

|    t |   only in cache |   only in fresh |   different close |
|-----:|----------------:|----------------:|------------------:|
| 2026 |               0 |              29 |                 1 |

## 3. The lab 4 crypto rule on each copy

| data | CAGR 2021 on | Sharpe | per year |
|---|---|---|---|
| cache | 32.2% | 0.96 | 2021 +149%, 2022 -24%, 2023 +55%, 2024 +37%, 2025 +33%, 2026 -3% |
| fresh 1 | 32.2% | 0.96 | 2021 +149%, 2022 -24%, 2023 +55%, 2024 +37%, 2025 +33%, 2026 -3% |
| fresh 2 | 32.2% | 0.96 | 2021 +149%, 2022 -24%, 2023 +55%, 2024 +37%, 2025 +33%, 2026 -3% |
| what lab 4 used (from its saved total) | 32.1% | 0.80 | 2021 +149%, 2022 -24%, 2023 +55%, 2024 +37%, 2025 +33%, 2026 -3% |

Largest daily difference between copies: cache vs fresh 1 0.00%, fresh 2 vs fresh 1 0.00%, lab 4 vs fresh 1 0.00%.

