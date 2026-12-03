# Lab round 4: a tougher backtest

Run 2026-12-03 19:52 UTC

## 1. Survivorship: the S&P 500 as it really was each day

S&P 500 members since 2015: 745 tickers; Alpaca has prices for 743 (100% of member days). Missing ones are mostly old tickers that changed name; they slightly flatter the result still.

| strategy | stocks | CAGR | worst drop | Sharpe | before 2023 | 2023 on |
|---|---|---|---|---|---|---|
| Daily dips | today's 100 biggest (old test) | 7.7% | -12.8% | 0.76 | 5.8% | 11.1% |
| Daily dips | 100 most traded S&P members at the time | 6.2% | -20.4% | 0.56 | 1.5% | 15.3% |
| Daily dips | all S&P 500 members at the time | 2.7% | -23.4% | 0.27 | 3.0% | 2.1% |
| Swing | today's 100 biggest (old test) | 14.3% | -20.1% | 0.88 | 16.4% | 10.7% |
| Swing | 100 most traded S&P members at the time | 9.3% | -32.7% | 0.57 | 4.7% | 18.2% |
| Swing | all S&P 500 members at the time | 6.7% | -33.1% | 0.43 | 2.6% | 14.4% |

Not found on Alpaca (sample): BRCM, PCP

## 2. Long history (free daily data, 1993 on)

| strategy | period | CAGR | worst drop | Sharpe | CAGR before 2016 | 2016 on | buy and hold same years |
|---|---|---|---|---|---|---|---|
| Calm after the storm (SPY) | 1994 to 2026 | 4.3% | -37.6% | 0.41 | 2.3% | 8.4% | 10.7% (worst -55%) |
| Overnight weak close (SPY) | 1994 to 2026 | 2.9% | -14.6% | 0.52 | 2.5% | 3.8% | 10.7% (worst -55%) |
| Overnight every night (SPY, baseline) | 1994 to 2026 | 7.3% | -35.9% | 0.71 | 7.4% | 7.1% | 10.7% (worst -55%) |
| Overnight weak close (QQQ) | 2000 to 2026 | 4.1% | -29.7% | 0.56 | 2.8% | 6.0% | 8.5% (worst -80%) |
| Overnight every night (QQQ, baseline) | 2000 to 2026 | 8.0% | -36.2% | 0.62 | 6.9% | 9.7% | 8.5% (worst -80%) |
| Overnight weak close (IWM) | 2001 to 2026 | 4.8% | -16.4% | 0.69 | 3.9% | 6.1% | 8.3% (worst -59%) |
| Overnight every night (IWM, baseline) | 2001 to 2026 | 9.7% | -29.5% | 0.77 | 7.6% | 12.5% | 8.3% (worst -59%) |
| Pension month end (SPY vs TLT) | 2003 to 2026 | 4.7% | -9.8% | 0.81 | 5.7% | 3.5% | 10.9% (worst -55%) |

Pension months since 2002: bonds won by 2%+: 75 months, SPY +1.53% in the last 4 days; stocks won by 2%+: -0.20%. Before 2016: 1.69% vs -0.31%.

Bad years check (%):

| year | Calm after the storm (SPY) | Overnight weak close (SPY) | Overnight weak close (QQQ) | Overnight weak close (IWM) | Pension month end (SPY vs TLT) | SPY |
|---|---|---|---|---|---|---|
| 2000 | -12.6 | 10.1 | -8.0 |  |  | -9.7 |
| 2001 | 7.9 | -2.0 | -9.7 | 1.6 |  | -11.8 |
| 2002 | -20.2 | -6.3 | -12.8 | 9.1 |  | -21.6 |
| 2008 | -15.5 | -2.5 | -0.6 | -11.5 | 35.4 | -36.8 |
| 2011 | 3.1 | -0.9 | 8.4 | 2.9 | 16.7 | 1.9 |
| 2015 | 5.1 | -0.9 | -2.7 | 0.5 | 3.9 | 1.2 |
| 2018 | -0.6 | 2.4 | 7.2 | 5.9 | 12.3 | -4.6 |
| 2020 | 37.7 | 13.9 | 11.8 | 19.2 | -1.2 | 18.3 |
| 2022 | -4.2 | -3.5 | -7.3 | -0.3 | 9.8 | -18.2 |

## 3. How much could be luck

Bootstrap: 2,000 alternative histories rebuilt from 20 day chunks of the real one. Deflated Sharpe: chance the edge is real after trying about 60 ideas (above 95% is convincing, under 50% means it could easily be luck).

| strategy | CAGR (real) | 5% worst case CAGR | median | 5% best | chance of losing money | bad case worst drop | deflated Sharpe |
|---|---|---|---|---|---|---|---|
| Daily dips (no survivorship) | 6.2% | 0.5% | 6.3% | 12.3% | 4% | -36% | 2% |
| Swing (no survivorship) | 14.1% | 4.0% | 13.9% | 25.0% | 1% | -44% | 14% |
| IBS mean reversion (SPY) | 12.2% | 6.4% | 12.1% | 19.3% | 0% | -26% | 76% |
| Calm after the storm | 8.6% | 3.8% | 8.6% | 13.8% | 0% | -22% | 78% |
| Overnight weak close (QQQ) | 6.3% | 2.6% | 6.3% | 10.3% | 0% | -20% | 85% |
| QQQ momentum | 6.2% | 2.2% | 6.3% | 10.8% | 0% | -16% | 13% |
| Options wheel (model) | 8.3% | 2.8% | 8.3% | 14.6% | 1% | -38% | 7% |
| Pension month end (long) | 4.7% | 2.5% | 4.6% | 7.3% | 0% | -17% | 100% |
| Crypto trend + crash buying | 32.2% | 4.7% | 31.8% | 67.8% | 2% | -59% | 30% |

## 4. Walk forward (settings re-picked every year from the 3 years before)

| strategy | walk forward CAGR | Sharpe | fixed live settings CAGR | Sharpe | settings picked by year |
|---|---|---|---|---|---|
| Daily dips | 5.8% | 0.43 | 7.6% | 0.62 | 2019: rsi<5, 10 slots; 2020: rsi<5, 10 slots; 2021: rsi<15, 10 slots; 2022: rsi<15, 10 slots; 2023: rsi<5, 10 slots; 2024: rsi<10, 10 slots; 2025: rsi<10, 5 slots; 2026: rsi<10, 5 slots |
| Swing | 2.6% | 0.23 | 8.4% | 0.49 | 2019: 40/20; 2020: 40/20; 2021: 100/50; 2022: 20/10; 2023: 20/10; 2024: 100/50; 2025: 100/50; 2026: 55/20 |
| Calm after the storm | 8.4% | 0.77 | 11.6% | 1.13 | 2019: ratio 0.7, hold 40; 2020: ratio 0.6, hold 40; 2021: ratio 0.6, hold 40; 2022: ratio 0.6, hold 40; 2023: ratio 0.6, hold 20; 2024: ratio 0.5, hold 10; 2025: ratio 0.5, hold 20; 2026: ratio 0.5, hold 40 |
| Overnight (QQQ) | 6.0% | 0.53 | 6.4% | 0.80 | 2019: below 33%; 2020: every night; 2021: below 20%; 2022: below 20%; 2023: below 20%; 2024: below 50%; 2025: below 33%; 2026: every night |

## 5. Option fills: real prices vs the model (put leg, 2024 on)

78 real puts. Profit per contract: real $1,436 vs model $1,766. About 2.0%/yr real vs 2.5%/yr model on the cash set aside. Exits: {'50% profit': 76, 'expired': 2}

| symbol   |   trades |   real_profit |   model_profit |   real_prem |   model_prem |
|:---------|---------:|--------------:|---------------:|------------:|-------------:|
| BAC      |       19 |        256.3  |         278.69 |        0.22 |         0.24 |
| CSCO     |       16 |        535.77 |         655.53 |        0.55 |         0.62 |
| KO       |       15 |        129.11 |         130.17 |        0.13 |         0.14 |
| T        |       11 |         75.08 |          25.25 |        0.11 |         0.09 |
| WFC      |       17 |        439.61 |         676.12 |        0.39 |         0.59 |


## 6. Everything together (live money shares, rebalanced daily)

Includes T-bill interest on about 24% of the account kept idle (BIL, 2.1%/yr).
Without day trading (stocks in play, unproven) and with crypto only from 2021: CAGR 12.9%, worst drop -11.1%, Sharpe 1.30. SPY: 14.3%, -33.8%, 0.85.
Bootstrap: 5% worst case 6.7%/yr, median 10.3%, 5% best 13.9%; bad case worst drop -17%.

Correlation between strategies (daily):

|                              |   Daily dips (no survivorship) |   Swing (no survivorship) |   Calm after the storm |   Options wheel (model) |   QQQ momentum |   Crypto trend + crash buying |   Pension month end (long) |   IBS mean reversion (SPY) |
|:-----------------------------|-------------------------------:|--------------------------:|-----------------------:|------------------------:|---------------:|------------------------------:|---------------------------:|---------------------------:|
| Daily dips (no survivorship) |                           1    |                      0.36 |                   0.18 |                    0.28 |          -0.07 |                          0.09 |                       0.11 |                       0.34 |
| Swing (no survivorship)      |                           0.36 |                      1    |                   0.25 |                    0.26 |          -0.08 |                          0.09 |                       0.08 |                       0.27 |
| Calm after the storm         |                           0.18 |                      0.25 |                   1    |                    0.44 |          -0.06 |                          0.12 |                       0.19 |                       0.38 |
| Options wheel (model)        |                           0.28 |                      0.26 |                   0.44 |                    1    |           0    |                          0.16 |                       0.21 |                       0.57 |
| QQQ momentum                 |                          -0.07 |                     -0.08 |                  -0.06 |                    0    |           1    |                          0.01 |                       0.04 |                       0.04 |
| Crypto trend + crash buying  |                           0.09 |                      0.09 |                   0.12 |                    0.16 |           0.01 |                          1    |                       0    |                       0.11 |
| Pension month end (long)     |                           0.11 |                      0.08 |                   0.19 |                    0.21 |           0.04 |                          0    |                       1    |                       0.19 |
| IBS mean reversion (SPY)     |                           0.34 |                      0.27 |                   0.38 |                    0.57 |           0.04 |                          0.11 |                       0.19 |                       1    |

Per year: 2016 6.4%, 2017 12.4%, 2018 2.7%, 2019 8.8%, 2020 21.1%, 2021 23.8%, 2022 -4.6%, 2023 15.9%, 2024 23.8%, 2025 15.4%, 2026 18.3%

