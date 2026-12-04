# Lab 15: pairs trading, distance method (research only)

Run 2026-12-04 21:45 UTC.

Rules: each month a new group of pairs starts; 6 groups run at once, each gets 1/6 of the money):   formation: the last 252 trading days. Universe = the N S&P 500 members (as they were then) with   the most dollar volume and a full year of prices. Prices are scaled to 1 at the start; the pairs   with the smallest sum of squared differences are picked (each stock in one pair at most).   trading: the next 126 days. When a pair's gap (scaled price difference) closes beyond k standard   deviations of its formation gap, buy the cheap one and short the dear one (half the pair's money   each) at the NEXT day's open; close at the next open after the gap crosses zero, at the end of the   126 days, or when a leg is delisted (at its last close). A pair can reopen.   Money in a pair that is not open earns nothing (committed capital, as in the paper).   Costs 0.05% a side per leg, short borrow 0.5% a year.

## Results

From 2016-02-01 (119 monthly groups). Exposure = share of days with any pair open.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| pairs preset {"universe": 200, "pairs": 20, "k": 2.0, "delay": 1} | -0.0% | -0.01 | -6.5% | 2% | 60% | 3599 (332/yr) | 91% | 2016-2026 |
| same, trading at the signal close (unrealistic, shows the delay cost) | 0.1% | 0.06 | -5.9% | 2% | 60% | 3599 (332/yr) | 91% | 2016-2026 |
| 100 most traded, 20 pairs | 0.0% | 0.02 | -5.2% | 2% | 59% | 3371 (311/yr) | 91% | 2016-2026 |
| 200 most traded, 10 pairs | -0.0% | -0.01 | -6.7% | 2% | 59% | 1779 (164/yr) | 91% | 2016-2026 |
| open at 1.5 sd | -0.1% | -0.03 | -6.7% | 2% | 63% | 4421 (408/yr) | 91% | 2016-2026 |
| open at 2.5 sd | 0.0% | 0.02 | -5.8% | 2% | 57% | 3037 (280/yr) | 91% | 2016-2026 |
| all members (up to 500), 20 pairs | 0.2% | 0.19 | -3.0% | 1% | 60% | 3589 (331/yr) | 91% | 2016-2026 |
| preset with a stop at 4 sd | -3.2% | -2.39 | -30.1% | 1% | 40% | 40999 (3786/yr) | 91% | 2016-2026 |
| SPY buy and hold | 14.8% | 0.88 | -33.8% | 18% |  | 0 (0/yr) | 100% | 2016-2026 |

Preset trades: average -0.02% per pair trade after costs, median hold 48 days, 5.7% of trades lost more than 10%.

## Robustness

Grid (all with next open trading): 12 settings: Sharpe median -0.02 (worst -0.15, best 0.08); CAGR median -0.1%; 33% of settings made money; 0% beat SPY's Sharpe (0.88) over the same years.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| walk forward (2020 on) | -0.7% | -0.27 | -8.0% | 2% |  | 0 (0/yr) | 100% | 2020-2026 |
| preset, same years | 0.3% | 0.15 | -4.2% | 2% |  | 0 (0/yr) | 100% | 2020-2026 |
| SPY, same years | 14.2% | 0.77 | -33.8% | 20% |  | 0 (0/yr) | 100% | 2020-2026 |

Walk forward picks: 2020: u100 p10 k2.5, 2021: u200 p10 k1.5, 2022: u200 p10 k1.5, 2023: u200 p10 k2.5, 2024: u100 p20 k2.5, 2025: u100 p10 k2.5, 2026: u100 p10 k2.5

Luck checks on the preset: bootstrap 5% worst case -0.9%/yr, median -0.0%, chance of losing money 54%; deflated Sharpe 0% (after about 322 ideas tried).

## Market conditions

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| pairs preset |  |  |  | -1.1% | -2.3% | +3.4% | +0.3% | +0.3% | +0.4% |
| SPY |  |  |  | -18.7% | -33.5% | +57.8% | -24.1% | +57.6% | -18.6% |

Per year, preset: 2016 +0%, 2017 -2%, 2018 -2%, 2019 +2%, 2020 +2%, 2021 -2%, 2022 +2%, 2023 +1%, 2024 -1%, 2025 +0%, 2026 -0%

### Pairs preset: fit with the bot

Daily correlation: Daily dips -0.06, Swing -0.16, IBS (SPY) +0.11, Overnight (QQQ) +0.14, QQQ momentum +0.02, Options wheel +0.28, Pension +0.01, Whole bot +0.08, SPY +0.22.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 13.0% | 1.46 | -11.1% |
| bot 90% + this 10% | 11.6% | 1.46 | -10.2% |
| bot 80% + this 20% | 10.3% | 1.45 | -9.3% |

Same years (2016-02 to 2026-11). The 10% is taken pro rata from the other sleeves.

