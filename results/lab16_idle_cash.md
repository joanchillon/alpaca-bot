# Lab 16: the 12.9% in detail, and idle cash hybrids (research only)

Run 2026-12-04 22:18 UTC.

## A. Where the 12.9% comes from

Rebuilt from its parts: largest daily difference from the saved lab 4 series 1.04e-02 (does not match exactly).

Rebuilt today: CAGR 12.5%, Sharpe 1.40 (trading days), worst drop -11.1%. Days before 2021 (no crypto) differ by at most 5.4e-08; from 2021 by up to 1.0e-02, so any difference is in the crypto part (recomputed from today's crypto data).

Crypto part per year, rebuilt: 2021 +149%, 2022 -24%, 2023 +55%, 2024 +37%, 2025 +33%, 2026 -3%

Saved series, 2016-01 to 2026-12: CAGR 12.9%, worst drop -11.1%. Sharpe as printed in lab 4: 1.30. That figure is too low: the series has 618 weekend rows that are all zero (they come from crypto ideas stored in the same file), which dilute the daily average. On trading days only: Sharpe 1.44, same CAGR and drop. The 1.45 in the strategy research report is this trading day figure, measured on slightly different days.

| part | money share | CAGR on its own money | Sharpe | worst drop | approx. points of the bot's yearly return |
|---|---|---|---|---|---|
| Daily dips | 14% | 6.2% | 0.56 | -20.4% | 0.9 |
| Swing | 19% | 14.1% | 0.82 | -30.9% | 2.8 |
| IBS (SPY) | 10% | 12.2% | 0.99 | -19.5% | 1.2 |
| Calm after the storm | 3% | 8.6% | 0.89 | -19.2% | 0.3 |
| QQQ momentum | 15% | 4.5% | 0.66 | -11.2% | 0.7 |
| Options wheel (model) | 10% | 8.3% | 0.71 | -25.1% | 0.9 |
| Pension month end | 12% | 3.5% | 0.74 | -9.8% | 0.4 |
| Crypto trend + crash buying | 10% | 12.7% | 0.60 | -40.0% | 1.5 |
| Overnight QQQ (every night, day trading money) | 12.5% | 9.8% | 0.74 | -28.5% | 1.3 |
| Overnight IWM (every night, day trading money) | 12.5% | 12.4% | 0.89 | -31.4% | 1.6 |
| Idle cash in T-bills (BIL) | 24% | 2.1% | | | 0.4 |

Points are simple (average daily return x 252 x share); they add up to a bit more than the CAGR because compounding and volatility take some away. Crypto is in from 2021 only (zero before).

Per year: 2016 +6%, 2017 +12%, 2018 +3%, 2019 +9%, 2020 +21%, 2021 +24%, 2022 -5%, 2023 +16%, 2024 +24%, 2025 +15%, 2026 +18%

Correlation between the parts (trading days):

|                             |   Daily dips |   Swing |   IBS (SPY) |   Calm after the storm |   QQQ momentum |   Options wheel (model) |   Pension month end |   Crypto trend + crash buying |
|:----------------------------|-------------:|--------:|------------:|-----------------------:|---------------:|------------------------:|--------------------:|------------------------------:|
| Daily dips                  |         1    |    0.36 |        0.34 |                   0.18 |          -0.07 |                    0.28 |                0.11 |                          0.09 |
| Swing                       |         0.36 |    1    |        0.27 |                   0.25 |          -0.08 |                    0.26 |                0.08 |                          0.09 |
| IBS (SPY)                   |         0.34 |    0.27 |        1    |                   0.38 |           0.04 |                    0.57 |                0.19 |                          0.08 |
| Calm after the storm        |         0.18 |    0.25 |        0.38 |                   1    |          -0.05 |                    0.44 |                0.19 |                          0.07 |
| QQQ momentum                |        -0.07 |   -0.08 |        0.04 |                  -0.05 |           1    |                    0    |                0.04 |                          0.01 |
| Options wheel (model)       |         0.28 |    0.26 |        0.57 |                   0.44 |           0    |                    1    |                0.21 |                          0.13 |
| Pension month end           |         0.11 |    0.08 |        0.19 |                   0.19 |           0.04 |                    0.21 |                1    |                          0    |
| Crypto trend + crash buying |         0.09 |    0.09 |        0.08 |                   0.07 |           0.01 |                    0.13 |                0    |                          1    |

What this number does NOT include or assumes:

* No day trading results (its 10% earns nothing here; only its overnight use counts).
* Overnight every night at 12.5% each in QQQ and IWM, with no SPY filter (live now has the filter and half size after strong closes).
* Idle cash in plain T-bills (live now runs the crisis rule on it).
* Daily dips and swing signal and fill at the close (live decides at 15:25: lab 11 found about 0.9 and 0.7 points a year less on those sleeves), and dips without the 'SPY 12% above its average' filter.
* The options wheel is a model (Black Scholes, implied vol 1.1x realised, half the spread paid each way). Real 2024 to 2026 put prices earned about 20% less than the model (lab 4 section 5).
* Sleeves are rebalanced to their shares every day; the real bot lets them drift.

## B. Idle cash rules on their own (2007-06 on)

Idle cash rules, all decided at the month end close and traded at the next open, 0.03% a side,
   unused money in T-bills (13 week yield). Chosen before running, no tuning:
   R0 T-bills only
   R1 crisis rule (live): TLT, IEF, GLD, UUP, SH, DBC; each with a 126 day return above T-bills
      gets 1/6; the rest T-bills.
   R2 trend (lab 14 preset): 10 ETFs, 12 month return above T-bills, inverse volatility, long only.
   R3 half R1, half R2.
   R4 wider crisis rule: R1's six plus SPY, EFA, EEM, IWM, VNQ, 1/11 each when above T-bills over
      126 days; the five stock ETFs only while SPY is above its 200 day average.
   R5 switch: R2 while SPY is above its 200 day average at the month end, else R1.
   Pass mark (set before running): in every crash episode no more than 2 points worse than R1,
   worst drop no more than 2 points worse than R1, and a higher return than R1 overall.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| R0 T-bills | 1.5% | 13.18 | 0.0% | 0% |  | 0 (0/yr) | 100% | 2007-2026 |
| R1 crisis rule (live) | 3.9% | 0.71 | -9.8% | 6% |  | 0 (0/yr) | 100% | 2007-2026 |
| R2 trend (lab 14 preset) | 4.5% | 0.88 | -7.3% | 5% |  | 0 (0/yr) | 100% | 2007-2026 |
| R3 half crisis, half trend | 4.3% | 0.95 | -7.2% | 5% |  | 0 (0/yr) | 100% | 2007-2026 |
| R4 wider crisis rule | 4.7% | 0.78 | -8.5% | 6% |  | 0 (0/yr) | 100% | 2007-2026 |
| R5 switch on SPY 200 day | 4.2% | 0.70 | -7.8% | 6% |  | 0 (0/yr) | 100% | 2007-2026 |
| SPY (for scale) | 10.4% | 0.60 | -55.2% | 20% |  | 0 (0/yr) | 100% | 2007-2026 |

Sharpe over T-bills (fairer for rules that sit in cash): R1 0.45, R2 0.59, R3 0.62, R4 0.53, R5 0.46.

Crash protection, return in each episode:

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| R0 T-bills | +2.2% | +0.0% | +0.1% | +0.6% | +0.1% | +0.0% | +1.1% | +10.5% | +0.6% |
| R1 crisis rule (live) | +31.3% | +8.8% | +3.5% | +0.9% | +3.9% | -0.0% | +6.7% | +3.5% | +0.1% |
| R2 trend (lab 14 preset) | +12.3% | -4.0% | -1.7% | -3.5% | -4.5% | +2.9% | +1.4% | +10.3% | -5.2% |
| R3 half crisis, half trend | +21.5% | +2.3% | +0.9% | -1.3% | -0.4% | +1.4% | +4.1% | +6.9% | -2.6% |
| R4 wider crisis rule | +16.5% | -0.9% | -1.3% | -3.7% | -2.8% | +0.8% | +0.6% | +8.3% | -0.5% |
| R5 switch on SPY 200 day | +26.6% | +3.4% | +0.6% | -3.3% | -1.2% | -0.3% | +1.8% | +7.0% | -2.1% |
| SPY | -54.8% | -18.4% | -13.0% | -18.7% | -33.4% | +57.4% | -24.1% | +57.6% | -18.6% |

Pass mark check against R1:

| rule | higher return | worst drop within 2 pts | every crash within 2 pts | worst crash gap | verdict |
|---|---|---|---|---|---|
| R2 trend (lab 14 preset) | yes (4.5% vs 3.9%) | yes | no | -19.0 pts | fail |
| R3 half crisis, half trend | yes (4.3% vs 3.9%) | yes | no | -9.7 pts | fail |
| R4 wider crisis rule | yes (4.7% vs 3.9%) | yes | no | -14.8 pts | fail |
| R5 switch on SPY 200 day | yes (4.2% vs 3.9%) | yes | no | -5.4 pts | fail |

Average return on SPY's worst 5% of days: R0 +0.00%, R1 +0.37%, R2 -0.30%, R3 +0.03%, R4 -0.22%, R5 +0.08%.

Average share invested (not in T-bills): R1 50%, R2 62%, R4 55%, R5 63%.

Two halves (Sharpe, CAGR): R0 7.33/0.5% then 21.88/2.6%; R1 0.63/3.9% then 0.85/3.9%; R2 0.83/4.6% then 0.96/4.4%; R3 0.85/4.3% then 1.09/4.2%; R4 0.72/4.8% then 0.87/4.5%; R5 0.76/5.2% then 0.64/3.1% (split at 2017-03).

## C. Inside the whole bot (2016 on, trading days)

The bot's idle cash (about 24% of the account, as in lab 4) runs each rule instead of BIL. Both bot versions shown: as lab 4, and with the live overnight rules.

| bot version | idle cash rule | CAGR | Sharpe | worst drop | 2018 Q4 | 2020 Covid | 2022 bear | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|
| as lab 4 | R0 T-bills | 12.9% | 1.44 | -11.1% | -3.2% | -10.8% | -7.5% | -8.1% |
| as lab 4 | R1 crisis rule (live) | 13.4% | 1.49 | -10.9% | -3.2% | -10.0% | -6.3% | -8.2% |
| as lab 4 | R2 trend (lab 14 preset) | 13.4% | 1.39 | -12.3% | -4.2% | -11.9% | -7.5% | -9.4% |
| as lab 4 | R3 half crisis, half trend | 13.4% | 1.44 | -11.6% | -3.7% | -10.9% | -6.9% | -8.8% |
| as lab 4 | R4 wider crisis rule | 13.5% | 1.41 | -12.0% | -4.2% | -11.4% | -7.6% | -8.3% |
| as lab 4 | R5 switch on SPY 200 day | 13.2% | 1.40 | -12.0% | -4.1% | -11.1% | -7.3% | -8.7% |
| | | | | | | | | |
| live overnight rules | R0 T-bills | 11.7% | 1.53 | -6.1% | -3.8% | -4.9% | -4.6% | -5.5% |
| live overnight rules | R1 crisis rule (live) | 12.1% | 1.58 | -6.5% | -3.7% | -4.0% | -3.3% | -5.6% |
| live overnight rules | R2 trend (lab 14 preset) | 12.1% | 1.46 | -7.1% | -4.8% | -6.0% | -4.5% | -6.8% |
| live overnight rules | R3 half crisis, half trend | 12.1% | 1.52 | -6.8% | -4.3% | -5.0% | -3.9% | -6.2% |
| live overnight rules | R4 wider crisis rule | 12.3% | 1.47 | -7.0% | -4.8% | -5.6% | -4.7% | -5.8% |
| live overnight rules | R5 switch on SPY 200 day | 11.9% | 1.46 | -7.1% | -4.7% | -5.2% | -4.4% | -6.1% |
| | | | | | | | | |

