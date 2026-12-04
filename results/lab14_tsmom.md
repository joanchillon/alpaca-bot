# Lab 14: multi asset time series momentum (research only)

Run 2026-12-04 21:50 UTC.

Rules: last trading day of each month, traded at the next open):   signal: an asset's return over the last L months minus T-bills over the same months; positive =   long, negative = flat (or short in the long short version). "blend" = average of the 1, 3, 6   and 12 month signals (so the position can be partial).   size: "equal" 1/N each; "invvol" weights inversely proportional to 3 month volatility, scaled so   that all assets long would be 100% invested; "vt10" scales the whole book to 10% expected yearly   volatility (3 month covariance), capped at 100% (or 150%) gross.   Unused money earns T-bills. Costs 0.03% a side, short borrow 0.5% a year.

Assets and first day: SPY 2002-01, IWM 2002-01, EFA 2002-01, EEM 2003-04, VNQ 2004-09, TLT 2002-07, IEF 2002-07, GLD 2004-11, DBC 2006-02, UUP 2007-03

## Results

From 2004-01-01. Exposure column = average share of money in the assets (the rest in T-bills).

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| TSMOM preset {"L": 12, "size": "invvol", "side": "long", "cap": 1.0} | 5.3% | 0.97 | -7.6% | 5% | 52% | 158 (7/yr) | 65% | 2004-2026 |
| long short, same sizing | 3.1% | 0.44 | -22.6% | 7% | 36% | 313 (14/yr) | 100% | 2004-2026 |
| blend 1/3/6/12, long only | 4.0% | 0.98 | -6.6% | 4% | 46% | 341 (15/yr) | 43% | 2004-2026 |
| blend, long short | 2.8% | 0.49 | -10.8% | 6% | 38% | 634 (28/yr) | 63% | 2004-2026 |
| 12 months, vol target 10%, cap 150% | 7.4% | 0.74 | -22.4% | 10% | 52% | 158 (7/yr) | 126% | 2004-2026 |
| 12 months, equal weight | 6.1% | 0.84 | -11.0% | 7% | 52% | 158 (7/yr) | 66% | 2004-2026 |
| control: all assets equal weight, always held | 7.3% | 0.68 | -34.8% | 11% |  | 0 (0/yr) | 100% | 2004-2026 |
| control: inverse volatility, always long (risk parity) | 6.4% | 0.91 | -15.9% | 7% |  | 0 (0/yr) | 100% | 2004-2026 |
| 60% SPY / 40% IEF | 7.9% | 0.78 | -32.5% | 11% |  | 0 (0/yr) | 100% | 2004-2026 |
| SPY buy and hold | 10.6% | 0.63 | -55.2% | 19% |  | 0 (0/yr) | 100% | 2004-2026 |

## Robustness

Grid: 40 settings: Sharpe median 0.60 (worst 0.10, best 0.99); CAGR median 4.1%; 100% of settings made money; 50% beat SPY's Sharpe (0.63) over the same years.

Sharpe by setting:

| sizing, side \ lookback months   |    1 |    3 |    6 |   12 |   blend |
|:---------------------------------|-----:|-----:|-----:|-----:|--------:|
| equal long                       | 0.74 | 0.85 | 0.85 | 0.84 |    0.87 |
| equal ls                         | 0.15 | 0.27 | 0.35 | 0.38 |    0.42 |
| invvol long                      | 0.84 | 0.99 | 0.98 | 0.97 |    0.98 |
| invvol ls                        | 0.1  | 0.35 | 0.41 | 0.44 |    0.49 |
| vt10 long                        | 0.65 | 0.82 | 0.85 | 0.78 |    0.86 |
| vt10 ls                          | 0.14 | 0.39 | 0.5  | 0.53 |    0.55 |

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| walk forward (2008 on, best of previous 3 years) | 3.5% | 0.51 | -16.3% | 7% |  | 0 (0/yr) | 100% | 2008-2026 |
| preset, same years | 4.2% | 0.84 | -7.3% | 5% |  | 0 (0/yr) | 100% | 2008-2026 |
| risk parity control, same years | 5.4% | 0.78 | -15.9% | 7% |  | 0 (0/yr) | 100% | 2008-2026 |
| SPY, same years | 10.9% | 0.62 | -51.9% | 20% |  | 0 (0/yr) | 100% | 2008-2026 |

Walk forward picks: 2008: L12 invvol long cap1.0, 2009: Lblend invvol long cap1.0, 2010: L6 invvol long cap1.0, 2011: L3 invvol long cap1.0, 2012: L3 vt10 long cap1.5, 2013: L3 vt10 long cap1.5, 2014: L12 vt10 long cap1.5, 2015: L12 vt10 long cap1.5, 2016: L12 equal ls cap1.0, 2017: L6 vt10 long cap1.5, 2018: L6 vt10 long cap1.5, 2019: L6 invvol long cap1.0, 2020: L6 invvol long cap1.0, 2021: L1 invvol long cap1.0, 2022: L3 vt10 long cap1.0, 2023: L6 vt10 ls cap1.5, 2024: Lblend invvol long cap1.0, 2025: Lblend invvol long cap1.0, 2026: Lblend invvol long cap1.0

Luck checks on the preset: bootstrap 5% worst case 3.6%/yr, median 5.3%, chance of losing money 0%; deflated Sharpe 2% (after about 270 ideas tried).

First half (to 2015): Sharpe 1.07; second half: 0.87.

## Market conditions

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| TSMOM preset | +12.3% | -4.0% | -1.7% | -3.5% | -4.5% | +2.9% | +1.4% | +10.3% | -5.2% |
| long short | +35.2% | -5.7% | +2.9% | -3.6% | +2.9% | -6.0% | +15.7% | -3.1% | -3.8% |
| risk parity control | -8.5% | -2.5% | -6.4% | -3.8% | -11.8% | +12.4% | -12.6% | +18.0% | -6.8% |
| 60/40 | -32.2% | -6.5% | -5.1% | -10.0% | -18.6% | +31.6% | -20.7% | +33.3% | -10.4% |
| SPY | -54.8% | -18.4% | -13.0% | -18.7% | -33.4% | +57.4% | -24.1% | +57.6% | -18.6% |

Per year, preset: 2004 +11%, 2005 +7%, 2006 +12%, 2007 +12%, 2008 +9%, 2009 -2%, 2010 +8%, 2011 +4%, 2012 +5%, 2013 +6%, 2014 +4%, 2015 +0%, 2016 +0%, 2017 +8%, 2018 -3%, 2019 +8%, 2020 +1%, 2021 +5%, 2022 +0%, 2023 +4%, 2024 +6%, 2025 +11%, 2026 +6%

Correlation with the bot's crisis sleeve (lab 5, idle cash): +0.39.

### TSMOM preset: fit with the bot

Daily correlation: Daily dips +0.43, Swing +0.40, IBS (SPY) +0.42, Overnight (QQQ) +0.38, QQQ momentum -0.03, Options wheel +0.43, Pension +0.15, Whole bot +0.55, SPY +0.45.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 12.9% | 1.45 | -11.1% |
| bot 90% + this 10% | 12.0% | 1.46 | -10.4% |
| bot 80% + this 20% | 11.1% | 1.46 | -9.9% |

Same years (2016-01 to 2026-12). The 10% is taken pro rata from the other sleeves.

### TSMOM long short: fit with the bot

Daily correlation: Daily dips +0.28, Swing +0.23, IBS (SPY) +0.04, Overnight (QQQ) -0.03, QQQ momentum -0.05, Options wheel -0.10, Pension +0.01, Whole bot +0.10, SPY -0.09.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 12.9% | 1.45 | -11.1% |
| bot 90% + this 10% | 11.6% | 1.45 | -9.8% |
| bot 80% + this 20% | 10.4% | 1.43 | -8.6% |

Same years (2016-01 to 2026-12). The 10% is taken pro rata from the other sleeves.

