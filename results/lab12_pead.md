# Lab 12: post earnings announcement drift (research only)

Run 2026-12-04 21:51 UTC. buy at the open two trading days after d (the first open after the EAR window closes),
equal slots (1/K of the sleeve each), hold H trading days and sell at the close, or sell earlier at
the close if the stock is delisted. Optional: only buy when SPY closed above its 200 day average the
day before. Costs 0.10% a side (wider than the bot's usual 0.05% because spreads are wider after
earnings), short borrow 0.5%/yr in the long short version.

## Data

* Prices: 743 S&P 500 members since 2015 (Alpaca), delisted ones included.
* **SEC EDGAR refuses requests from GitHub's servers (HTTP 403), so official earnings dates and EPS surprises could not be loaded.** Every result below uses the stand in: earnings days found from trading volume (3x the normal volume, no spike in the previous 40 days). Most such days in S&P 500 stocks are earnings days, but some are other news (deals, guidance, index changes), and the EPS surprise (SUE) version of PEAD could not be tested.
* Volume spike events: 11687 (about 2.1 per stock per year; earnings alone would be 4).

## Results

Preset fixed before running: {"signal": "EAR", "pct": 90, "hold": 40, "slots": 20, "spy": false}. Events: volume spike days. From mid 2016 (one year of events needed first).

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| PEAD preset (EAR top 10%, hold 40 days, 20 slots) | 4.6% | 0.36 | -31.1% | 16% | 53% | 901 (86/yr) | 66% | 2016-2026 |
| events = volume 2x normal (25602 events) | 7.4% | 0.45 | -34.4% | 20% | 56% | 1168 (111/yr) | 100% | 2016-2026 |
| events = volume 5x normal (3307 events) | 2.5% | 0.39 | -15.1% | 7% | 56% | 324 (31/yr) | 95% | 2016-2026 |
| short the worst 10% (EAR), 40 days | -13.5% | -0.63 | -78.8% | 20% | 46% | 929 (89/yr) | 100% | 2016-2026 |
| long short, half each | -3.5% | -0.53 | -34.0% | 6% |  | 0 (0/yr) | 100% | 2016-2026 |
| preset with 0.05% a side costs | 5.0% | 0.38 | -31.0% | 16% | 54% | 901 (86/yr) | 100% | 2016-2026 |
| preset with 0.20% a side costs | 3.7% | 0.30 | -31.2% | 16% | 52% | 901 (86/yr) | 100% | 2016-2026 |
| preset with a 10% stop (at the close) | 1.7% | 0.20 | -27.8% | 12% | 49% | 998 (95/yr) | 100% | 2016-2026 |
| SPY buy and hold | 14.4% | 0.85 | -33.8% | 18% |  | 0 (0/yr) | 100% | 2016-2026 |
| control: buy every earnings event, 60 slots | 9.9% | 0.59 | -41.4% | 19% | 56% | 3837 (366/yr) | 100% | 2016-2026 |

## Does the drift exist? Next 40 day return minus SPY, by reaction decile (volume spike days)

| reaction decile (1 = worst) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| average next 40 days vs SPY | +0.3% | -0.4% | +0.3% | +0.2% | -0.0% | -0.7% | -0.5% | -0.9% | -0.8% | -0.8% |
| events | 1155 | 1103 | 1167 | 1153 | 1131 | 1109 | 1079 | 1118 | 1098 | 1160 |

## Robustness

Grid: 32 settings: Sharpe median 0.33 (worst -0.00, best 0.54); CAGR median 3.9%; 97% of settings made money; 0% beat SPY's Sharpe (0.85) over the same years.

Walk forward (each year uses the best setting of the previous 2 years, 2019 on):

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| walk forward | 3.1% | 0.26 | -46.3% | 20% |  | 0 (0/yr) | 99% | 2019-2026 |
| preset, same years | 4.2% | 0.32 | -31.1% | 18% | 53% | 673 (85/yr) | 100% | 2019-2026 |
| SPY, same years | 16.2% | 0.89 | -33.8% | 19% |  | 0 (0/yr) | 100% | 2019-2026 |

Picks: 2019: ear p90 h40 k20 spy, 2020: ear p80 h60 k10, 2021: ear p90 h60 k20, 2022: ear p80 h40 k10, 2023: ear p80 h20 k20, 2024: ear p80 h20 k10, 2025: ear p90 h20 k20, 2026: ear p80 h20 k20

Sharpe by hold and percentile (EAR, 20 slots):

|   percentile \ hold days |   10 |   20 |   40 |   60 |
|-------------------------:|-----:|-----:|-----:|-----:|
|                       80 | 0.11 | 0.44 | 0.51 | 0.47 |
|                       90 | 0.08 | 0.29 | 0.36 | 0.52 |

Luck checks on the preset: bootstrap 5% worst case -2.8%/yr, median 4.6%, chance of losing money 15%; deflated Sharpe 0% (after about 92 ideas tried).

## Market conditions

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| PEAD preset |  |  |  | -15.6% | -30.5% | +34.2% | -15.4% | +11.0% | -21.0% |
| PEAD long short |  |  |  | +1.1% | +5.7% | -8.3% | +2.0% | -8.1% | -6.5% |
| SPY |  |  |  | -18.7% | -33.5% | +57.8% | -24.1% | +57.6% | -18.6% |

Per year, preset: 2016 -1%, 2017 +16%, 2018 +0%, 2019 +16%, 2020 +6%, 2021 -3%, 2022 -4%, 2023 +9%, 2024 +2%, 2025 -0%, 2026 +10%

Per year, SPY: 2016 +8%, 2017 +22%, 2018 -5%, 2019 +31%, 2020 +18%, 2021 +29%, 2022 -18%, 2023 +26%, 2024 +25%, 2025 +18%, 2026 +8%

First half (to 2021-08): 0.48 Sharpe; second half: 0.22.

### PEAD preset: fit with the bot

Daily correlation: Daily dips +0.34, Swing +0.41, IBS (SPY) +0.56, Overnight (QQQ) +0.52, QQQ momentum -0.03, Options wheel +0.76, Pension +0.21, Whole bot +0.68, SPY +0.84.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 13.5% | 1.49 | -11.1% |
| bot 90% + this 10% | 12.6% | 1.36 | -13.1% |
| bot 80% + this 20% | 11.8% | 1.22 | -15.2% |

Same years (2016-06 to 2026-11). The 10% is taken pro rata from the other sleeves.

### PEAD long short: fit with the bot

Daily correlation: Daily dips +0.03, Swing +0.21, IBS (SPY) -0.08, Overnight (QQQ) -0.10, QQQ momentum -0.02, Options wheel -0.19, Pension -0.01, Whole bot -0.01, SPY -0.14.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 13.5% | 1.49 | -11.1% |
| bot 90% + this 10% | 11.7% | 1.45 | -9.5% |
| bot 80% + this 20% | 10.0% | 1.38 | -8.1% |

Same years (2016-06 to 2026-11). The 10% is taken pro rata from the other sleeves.

