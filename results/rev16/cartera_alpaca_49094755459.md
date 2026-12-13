# Replica con datos de Alpaca

```
{
 "tipo": "BACKTEST (<=2022) y OOS 2023+ no ciego; datos Alpaca SIP diarios",
 "run": "49094755459",
 "sha_codigo": "fabe910d15c52ce0920ac022df939200bdcde69f",
 "script_sha256": "a5ed224a00bd946a2bd7e8c95541271119a57e6bc0dd65b35d1097fe4bece4b6",
 "series_entrada": {
  "series_day_47714984741.csv": "e7baf439701884fa55c225a2094f86874fe190f6a8cc1959cd29d680df86ea3a",
  "series_momo_47712856696.csv": "7f961dd8f54c532bfdeac36032c64acc9b81e18003cf8173dabd1a7efd68cb7f",
  "series_daily_swing_47713005711.csv": "c98bfee136d45c3505e4701206b23c5ef7de48aef3fe9b3902a77b2002e81518"
 },
 "coste_etf_pb": 1.0,
 "peso_en_bil_limites": 0.19999999999999996,
 "barras": {
  "SPY": [
   2752,
   "2016-01-04",
   "2026-12-11"
  ],
  "BIL": [
   2752,
   "2016-01-04",
   "2026-12-11"
  ],
  "TLT": [
   2752,
   "2016-01-04",
   "2026-12-11"
  ],
  "QQQ": [
   2752,
   "2016-01-04",
   "2026-12-11"
  ],
  "IVV": [
   2752,
   "2016-01-04",
   "2026-12-11"
  ]
 },
 "excluye": "wheel y crypto",
 "generado_utc": "2026-12-13T09:50:08+00:00"
}
```

## Sleeves

| serie | CAGR | Sharpe | t | peor caida | alfa | t alfa | SPY igual riesgo | dsr/entradas |
|---|---|---|---|---|---|---|---|---|
| calm|BACKTEST | 8.6% | 0.69 | 1.68 | -19.2% | 4.0% | 1.08 | 7.2% | 13 |
| calm|OOS | 14.3% | 1.13 | 2.24 | -6.7% | 5.4% | 1.69 | 11.9% | 9 |
| pension|BACKTEST | 4.4% | 0.65 | 1.73 | -9.7% | 2.6% | 1.32 | 4.2% | 20 |
| pension|OOS | 7.3% | 0.94 | 1.86 | -2.7% | 2.2% | 1.65 | 7.2% | 10 |
| ibs|BACKTEST | 12.9% | 0.95 | 2.51 | -20.4% | 6.8% | 1.66 | 8.4% | 193 |
| ibs|OOS | 10.7% | 0.56 | 1.11 | -10.9% | -1.1% | -0.32 | 14.7% | 105 |
| overnight|BACKTEST | 3.9% | 0.28 | 0.74 | -29.0% | -1.8% | -0.48 | 9.1% |  |
| overnight|OOS | 11.7% | 0.56 | 1.11 | -18.6% | 1.0% | 0.21 | 16.7% |  |

## Cartera (OOS 2023+)

| serie | CAGR | Sharpe | t | peor caida | alfa | t alfa | SPY igual riesgo | dsr/entradas |
|---|---|---|---|---|---|---|---|---|
| los_8|alloc|fijo | 8.1% | 0.44 | 0.87 | -9.0% | -1.7% | -0.62 | 12.8% | 0.02 |
| los_8|alloc|walk_forward | 8.1% | 0.44 | 0.87 | -9.0% | -1.7% | -0.62 | 12.8% | 0.02 |
| los_8|iguales|fijo | 8.0% | 0.53 | 1.04 | -7.0% | -1.4% | -0.77 | 11.1% | 0.03 |
| los_8|iguales|walk_forward | 8.0% | 0.53 | 1.04 | -7.0% | -1.4% | -0.77 | 11.1% | 0.03 |
| los_8|inv_vol|fijo | 5.0% | 0.11 | 0.22 | -5.1% | -3.2% | -2.19 | 9.5% | 0.00 |
| los_8|inv_vol|walk_forward | 4.8% | 0.09 | 0.17 | -4.9% | -3.2% | -2.35 | 9.3% | 0.00 |
| los_8|min_var|fijo | -0.6% | -1.63 | -3.23 | -8.1% | -6.5% | -5.21 | 7.5% | 0.00 |
| los_8|min_var|walk_forward | -0.5% | -1.71 | -3.38 | -7.0% | -6.2% | -5.18 | 7.3% | 0.00 |
| los_8|max_sharpe|fijo | 11.4% | 0.87 | 1.72 | -6.8% | 1.0% | 0.46 | 12.0% | 0.11 |
| los_8|max_sharpe|walk_forward | 9.6% | 0.98 | 1.94 | -4.3% | 1.3% | 0.88 | 9.4% | 0.16 |
| sin_day|alloc|fijo | 12.1% | 0.79 | 1.56 | -9.1% | 1.4% | 0.44 | 13.7% | 0.09 |
| sin_day|alloc|walk_forward | 12.1% | 0.79 | 1.56 | -9.1% | 1.4% | 0.44 | 13.7% | 0.09 |
| sin_day|iguales|fijo | 12.1% | 0.97 | 1.91 | -7.6% | 1.8% | 0.85 | 11.8% | 0.16 |
| sin_day|iguales|walk_forward | 12.1% | 0.97 | 1.91 | -7.6% | 1.8% | 0.85 | 11.8% | 0.16 |
| sin_day|inv_vol|fijo | 10.6% | 0.99 | 1.96 | -5.5% | 1.5% | 0.94 | 10.3% | 0.16 |
| sin_day|inv_vol|walk_forward | 10.5% | 1.01 | 2.00 | -5.3% | 1.5% | 0.99 | 10.0% | 0.17 |
| sin_day|min_var|fijo | 7.5% | 0.80 | 1.57 | -2.5% | 0.9% | 0.67 | 8.0% | 0.08 |
| sin_day|min_var|walk_forward | 7.4% | 0.87 | 1.71 | -1.9% | 1.1% | 0.87 | 7.6% | 0.10 |
| sin_day|max_sharpe|fijo | 11.4% | 0.87 | 1.72 | -6.8% | 1.0% | 0.46 | 12.0% | 0.11 |
| sin_day|max_sharpe|walk_forward | 9.6% | 0.98 | 1.94 | -4.3% | 1.3% | 0.88 | 9.4% | 0.16 |
| sin_day_momo|alloc|fijo | 15.3% | 0.88 | 1.73 | -11.7% | 3.0% | 0.75 | 16.1% | 0.12 |
| sin_day_momo|alloc|walk_forward | 15.3% | 0.88 | 1.73 | -11.7% | 3.0% | 0.75 | 16.1% | 0.12 |
| sin_day_momo|iguales|fijo | 14.1% | 1.04 | 2.07 | -8.5% | 2.8% | 1.18 | 13.0% | 0.20 |
| sin_day_momo|iguales|walk_forward | 14.1% | 1.04 | 2.07 | -8.5% | 2.8% | 1.18 | 13.0% | 0.20 |
| sin_day_momo|inv_vol|fijo | 13.0% | 1.13 | 2.23 | -7.1% | 2.8% | 1.49 | 11.5% | 0.24 |
| sin_day_momo|inv_vol|walk_forward | 12.7% | 1.15 | 2.27 | -6.7% | 2.8% | 1.57 | 11.1% | 0.26 |
| sin_day_momo|min_var|fijo | 9.7% | 1.34 | 2.66 | -3.9% | 2.9% | 2.12 | 8.1% | 0.39 |
| sin_day_momo|min_var|walk_forward | 9.4% | 1.37 | 2.70 | -3.1% | 2.7% | 2.16 | 7.8% | 0.41 |
| sin_day_momo|max_sharpe|fijo | 10.0% | 1.12 | 2.21 | -4.7% | 1.8% | 1.36 | 9.1% | 0.23 |
| sin_day_momo|max_sharpe|walk_forward | 8.9% | 1.19 | 2.35 | -3.2% | 1.9% | 1.66 | 7.9% | 0.28 |
| SPY | 18.3% | 0.88 | 1.74 | -18.8% | 0.0% | 19.91 | 18.3% |  |

## Walk-forward de pesos (ajuste hasta 2024-05)

| esquema | alfa | t | desde | hasta |
|---|---|---|---|---|
| ALLOC | -2.7% | -1.06 | 2020-02-03 | 2024-05-31 |
| W1 | -3.4% | -2.06 | 2020-02-03 | 2024-05-31 |
| W2 | 1.2% | 0.52 | 2020-02-03 | 2024-05-31 |
| W3 | -3.2% | -1.57 | 2020-02-03 | 2024-05-31 |
| W4 | -3.1% | -1.16 | 2020-02-03 | 2024-05-31 |
| W5 | -0.8% | -0.70 | 2020-02-03 | 2024-05-31 |

## Limites A 2.5 (sin wheel ni crypto, ese peso en BIL: la caida sale menor que con ellos)

| periodo | CAGR | vol | peor caida | peor dia | dias<=-1%/ano | dias<=-2%/ano | dias<=-3% |
|---|---|---|---|---|---|---|---|
| todo | 5.6% | 5.8% | -7.4% | -2.1% | 3.3 | 0.1 | 0 |
| BACKTEST | 2.7% | 4.9% | -7.4% | -1.9% | 2.0 | 0.0 | 0 |
| OOS | 8.7% | 6.6% | -6.4% | -2.1% | 4.6 | 0.3 | 0 |
