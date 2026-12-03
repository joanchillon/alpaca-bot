# Lab round 5: gaining from a crisis

Run 2026-12-03 18:20 UTC. From mid 2007; assets: TLT, IEF, GLD, UUP, SH, DBC (inverse S&P is SH), T-bills = BIL. ETF costs 0.005% a side.

## A. Crisis sleeve on its own

| rule | CAGR | worst drop | Sharpe | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2022 bear | 2025 tariff drop | normal years (2010-2019, 2023-2024) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mom 252d, monthly | 2.3% | -12.7% | 0.47 | +4.9% | +4.2% | +1.3% | -1.2% | +3.7% | +6.0% | +0.1% | 1.9%/yr |
| mom 126d, monthly | 3.7% | -9.6% | 0.69 | +26.5% | +8.6% | +3.9% | +0.9% | +4.0% | +7.7% | -0.2% | 2.0%/yr |
| mom 63d, weekly | 3.7% | -10.6% | 0.66 | +26.8% | +9.5% | +0.3% | +3.3% | +7.0% | +6.5% | +1.1% | 2.2%/yr |
| sma 200d, monthly | 2.7% | -11.9% | 0.52 | +15.7% | +5.8% | +0.5% | +0.6% | +8.0% | +7.3% | -0.5% | 1.3%/yr |
| mom 63d, weekly, best 2 | 3.8% | -28.2% | 0.34 | +41.3% | +8.3% | -5.3% | +6.0% | +13.3% | +9.2% | +6.1% | 1.3%/yr |
| mom 126d, monthly, best 3 | 6.1% | -19.1% | 0.65 | +40.0% | +10.5% | +5.5% | +1.2% | +5.7% | +18.6% | -4.7% | 3.1%/yr |
| T-bills only (BIL) | 1.4% | -0.8% | 2.84 | +2.7% | +0.0% | -0.0% | +0.5% | +0.3% | +0.6% | +0.6% | 1.2%/yr |
| Bonds and gold 50/50 always | 6.4% | -32.7% | 0.55 | +27.3% | +19.7% | +13.9% | +4.8% | +5.3% | -18.8% | +1.3% | 6.6%/yr |
| SPY buy and hold | 10.4% | -55.2% | 0.60 | -55.2% | -18.6% | -13.0% | -19.3% | -33.7% | -24.5% | -18.8% | 15.9%/yr |

## B. Overnight every night, with crash filters (from the 1990s)

| version | CAGR | worst drop | Sharpe | 2008 | 2020 | 2022 |
|---|---|---|---|---|---|---|
| QQQ every night | 8.0% | -36.2% | 0.62 | -17.4% | 22.8% | -22.8% |
| QQQ only when SPY above 200d avg | 8.3% | -22.3% | 0.97 | 0.0% | 24.4% | -14.0% |
| QQQ skip top 10% volatility days | 7.5% | -36.1% | 0.68 | -15.9% | 41.0% | -13.2% |
| QQQ both filters | 7.7% | -18.4% | 0.98 | 0.0% | 28.8% | -11.2% |
| IWM every night | 9.7% | -29.5% | 0.77 | -18.4% | 36.5% | -10.8% |
| IWM only when SPY above 200d avg | 9.1% | -19.6% | 1.04 | 0.5% | 36.1% | -8.4% |
| IWM skip top 10% volatility days | 10.3% | -23.4% | 0.96 | -12.5% | 61.7% | -4.5% |
| IWM both filters | 8.6% | -19.9% | 1.05 | 0.5% | 41.0% | -6.3% |

## C. The whole bot (2016 on) with a crisis sleeve

Idle cash version: the ~24% of the account that sits idle runs the crisis sleeve instead of plain T-bills (it can be sold any time). Own money version: the sleeve gets X% and every other strategy shrinks to make room.

| version | CAGR | worst drop | Sharpe | 2018 Q4 | 2020 Covid | 2022 bear | 2025 drop | bad luck 5% CAGR |
|---|---|---|---|---|---|---|---|---|
| bot now | 11.5% | -14.6% | 1.13 | -2.9% | -14.6% | -10.5% | -9.8% | 5.3% |
| + mom 252d, monthly on idle cash | 11.8% | -14.1% | 1.16 | -3.3% | -13.9% | -9.4% | -9.9% | 5.7% |
| + mom 126d, monthly on idle cash | 12.0% | -14.0% | 1.18 | -2.8% | -13.8% | -9.0% | -9.9% | 5.8% |
| + mom 63d, weekly on idle cash | 11.9% | -13.6% | 1.20 | -2.2% | -13.1% | -9.2% | -9.6% | 5.7% |
| + sma 200d, monthly on idle cash | 11.9% | -13.4% | 1.18 | -2.9% | -12.9% | -9.1% | -10.0% | 5.8% |
| + mom 63d, weekly, best 2 on idle cash | 12.2% | -13.2% | 1.19 | -1.6% | -11.7% | -8.5% | -8.5% | 5.9% |
| + mom 126d, monthly, best 3 on idle cash | 12.6% | -14.3% | 1.22 | -2.7% | -13.4% | -6.8% | -10.9% | 6.3% |
| 10% own money in mom 126d, monthly | 10.8% | -12.8% | 1.18 | -2.5% | -12.8% | -8.8% | -8.8% | 5.2% |
| 20% own money in mom 126d, monthly | 10.0% | -11.3% | 1.24 | -2.1% | -11.1% | -7.0% | -7.9% | 5.1% |

