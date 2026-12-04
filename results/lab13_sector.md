# Lab 13: sector and industry momentum (research only)

Run 2026-12-04 21:49 UTC.

Rules: checked once a month, on the last trading day's close, traded at the next day's open):   rank the sectors by their return over the last L months (optionally skipping the last month),   hold the best N equally; filter "abs": a picked sector whose return is below T-bills goes to   T-bills; filter "spy": everything to T-bills when SPY is below its 10 month average. Costs per side: sector SPDR ETFs 0.03%, industry ETFs 0.05%, French industry portfolios 0.10%.

## A. Sector ETFs (SPDR, 1999 on)

From 2000-01-01. 11 assets: XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY, XLRE, XLC.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| Sector momentum preset {"L": 6, "skip": 0, "N": 3, "filter": "abs"} | 7.5% | 0.53 | -29.7% | 16% | 56% | 282 (10/yr) | 94% | 2000-2026 |
| same, no filter | 8.1% | 0.52 | -50.4% | 18% | 58% | 288 (11/yr) | 100% | 2000-2026 |
| control: all sectors equal weight, monthly | 8.7% | 0.55 | -53.5% | 18% | 100% | 11 (0/yr) | 100% | 2000-2026 |
| SPY buy and hold | 8.1% | 0.50 | -55.2% | 19% |  | 0 (0/yr) | 100% | 2000-2026 |

Preset minus the equal weight control: -1.2 points a year; the momentum pick alone (no filter) minus control: -0.6 points a year.

Grid: 81 settings: Sharpe median 0.55 (worst 0.28, best 0.81); CAGR median 8.1%; 100% of settings made money; 74% beat SPY's Sharpe (0.50) over the same years.

Sharpe by lookback and number held:

|   best N \ lookback months (abs filter) |    1 |    3 |    6 |    9 |   12 |
|----------------------------------------:|-----:|-----:|-----:|-----:|-----:|
|                                       2 | 0.28 | 0.44 | 0.45 | 0.49 | 0.61 |
|                                       3 | 0.39 | 0.49 | 0.53 | 0.55 | 0.55 |
|                                       4 | 0.47 | 0.52 | 0.55 | 0.58 | 0.63 |

|   best N \ lookback months (no filter) |    1 |    3 |    6 |    9 |   12 |
|---------------------------------------:|-----:|-----:|-----:|-----:|-----:|
|                                      2 | 0.28 | 0.47 | 0.47 | 0.47 | 0.56 |
|                                      3 | 0.45 | 0.51 | 0.52 | 0.52 | 0.52 |
|                                      4 | 0.53 | 0.51 | 0.55 | 0.59 | 0.6  |

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| walk forward (2003 on, best of previous 3 years) | 10.0% | 0.63 | -43.1% | 18% |  | 0 (0/yr) | 100% | 2003-2026 |
| preset, same years | 8.9% | 0.61 | -29.7% | 16% |  | 0 (0/yr) | 100% | 2003-2026 |
| equal weight control, same years | 11.1% | 0.68 | -53.5% | 18% |  | 0 (0/yr) | 100% | 2003-2026 |
| SPY, same years | 11.3% | 0.67 | -55.2% | 19% |  | 0 (0/yr) | 100% | 2003-2026 |

Walk forward picks: 2003: L12 s1 N3 spy, 2004: L3 s1 N3 spy, 2005: L3 s1 N3 spy, 2006: L6 s0 N2 spy, 2007: L6 s1 N2 none, 2008: L12 s1 N2 none, 2009: L1 s0 N3 spy, 2010: L3 s1 N4 spy, 2011: L12 s1 N3 spy, 2012: L3 s1 N4 none, 2013: L3 s0 N4 none, 2014: L3 s0 N4 abs, 2015: L9 s1 N4 none, 2016: L9 s1 N4 none, 2017: L6 s1 N4 none, 2018: L12 s1 N3 none, 2019: L6 s0 N3 abs, 2020: L6 s1 N2 none, 2021: L3 s1 N2 none, 2022: L1 s0 N4 spy, 2023: L12 s1 N3 spy, 2024: L3 s0 N2 none, 2025: L12 s1 N2 abs, 2026: L1 s0 N3 spy

Luck checks on the preset: bootstrap 5% worst case 2.8%/yr, median 7.5%, chance of losing money 0%; deflated Sharpe 0% (after about 141 ideas tried).

First half (to 2013): Sharpe 0.48, momentum pick minus control -0.4 pts/yr; second half: Sharpe 0.58, -0.8 pts/yr.

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| Sector momentum preset | -20.7% | -12.4% | -10.7% | -14.9% | -29.5% | +38.4% | -7.1% | +29.4% | -20.7% |
| no filter | -49.5% | -13.1% | -7.5% | -14.9% | -29.5% | +60.9% | -7.2% | +29.4% | -20.7% |
| equal weight | -53.0% | -18.1% | -11.9% | -16.9% | -36.0% | +52.7% | -18.4% | +36.0% | -14.8% |
| SPY | -54.8% | -18.4% | -13.0% | -18.7% | -33.4% | +57.4% | -24.1% | +57.6% | -18.6% |

Per year, preset: 2000 +7%, 2001 -10%, 2002 -4%, 2003 +27%, 2004 +9%, 2005 +18%, 2006 +15%, 2007 +13%, 2008 -19%, 2009 +26%, 2010 -4%, 2011 +3%, 2012 +1%, 2013 +40%, 2014 +5%, 2015 -7%, 2016 +23%, 2017 +14%, 2018 -1%, 2019 +12%, 2020 +10%, 2021 +20%, 2022 -8%, 2023 +13%, 2024 +15%, 2025 +4%, 2026 +1%

## B. Industry ETFs (2007 on; today's surviving funds, so a bit flattered)

From 2007-06-01. 24 assets: SOXX, IBB, IGV, XBI, XHB, ITB, XME, XOP, XRT, KRE, KBE, IAI, ITA, IYT, XPH, IHI, IYZ, GDX, PBJ, FDN, PHO, IYR, OIH, TAN.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| Industry momentum preset {"L": 6, "skip": 0, "N": 3, "filter": "abs"} | 9.4% | 0.47 | -48.6% | 26% | 54% | 273 (14/yr) | 97% | 2007-2026 |
| same, no filter | 11.3% | 0.53 | -54.2% | 27% | 54% | 322 (17/yr) | 100% | 2007-2026 |
| control: all sectors equal weight, monthly | 8.7% | 0.48 | -55.8% | 23% | 96% | 24 (1/yr) | 100% | 2007-2026 |
| SPY buy and hold | 10.4% | 0.60 | -55.2% | 20% |  | 0 (0/yr) | 100% | 2007-2026 |

Preset minus the equal weight control: +0.7 points a year; the momentum pick alone (no filter) minus control: +2.6 points a year.

Grid: 81 settings: Sharpe median 0.45 (worst 0.27, best 0.61); CAGR median 8.6%; 100% of settings made money; 1% beat SPY's Sharpe (0.60) over the same years.

Sharpe by lookback and number held:

|   best N \ lookback months (abs filter) |    1 |    3 |    6 |    9 |   12 |
|----------------------------------------:|-----:|-----:|-----:|-----:|-----:|
|                                       2 | 0.27 | 0.31 | 0.37 | 0.4  | 0.52 |
|                                       3 | 0.35 | 0.38 | 0.47 | 0.51 | 0.51 |
|                                       4 | 0.31 | 0.42 | 0.51 | 0.52 | 0.53 |

|   best N \ lookback months (no filter) |    1 |    3 |    6 |    9 |   12 |
|---------------------------------------:|-----:|-----:|-----:|-----:|-----:|
|                                      2 | 0.33 | 0.36 | 0.39 | 0.41 | 0.49 |
|                                      3 | 0.43 | 0.43 | 0.53 | 0.52 | 0.49 |
|                                      4 | 0.41 | 0.46 | 0.57 | 0.56 | 0.49 |

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| walk forward (2010 on, best of previous 3 years) | 10.2% | 0.50 | -49.2% | 27% |  | 0 (0/yr) | 100% | 2010-2026 |
| preset, same years | 12.6% | 0.59 | -38.4% | 26% |  | 0 (0/yr) | 100% | 2010-2026 |
| equal weight control, same years | 11.5% | 0.65 | -39.7% | 20% |  | 0 (0/yr) | 100% | 2010-2026 |
| SPY, same years | 13.8% | 0.84 | -33.7% | 17% |  | 0 (0/yr) | 100% | 2010-2026 |

Walk forward picks: 2010: L12 s0 N4 spy, 2011: L9 s1 N3 spy, 2012: L9 s1 N3 spy, 2013: L3 s0 N2 abs, 2014: L3 s0 N4 abs, 2015: L12 s0 N4 none, 2016: L6 s0 N2 none, 2017: L6 s0 N2 none, 2018: L6 s1 N3 spy, 2019: L3 s1 N2 spy, 2020: L9 s1 N4 none, 2021: L3 s0 N3 none, 2022: L9 s1 N4 none, 2023: L12 s0 N2 none, 2024: L9 s1 N4 none, 2025: L12 s0 N2 none, 2026: L12 s0 N2 none

Luck checks on the preset: bootstrap 5% worst case 0.3%/yr, median 9.6%, chance of losing money 5%; deflated Sharpe 0% (after about 231 ideas tried).

First half (to 2017): Sharpe 0.46, momentum pick minus control +4.5 pts/yr; second half: Sharpe 0.49, +0.6 pts/yr.

| strategy | 2008 crash | 2011 debt scare | 2015/16 selloff | 2018 Q4 | 2020 Covid | 2020 rebound | 2022 bear | 2023/24 bull | 2025 tariff drop |
|---|---|---|---|---|---|---|---|---|---|
| Industry momentum preset | -40.3% | -25.4% | -16.6% | -21.4% | -36.4% | +86.6% | -14.9% | +27.0% | -22.9% |
| no filter | -50.3% | -27.8% | -19.7% | -21.4% | -36.4% | +86.6% | -14.2% | +27.0% | -22.9% |
| equal weight | -54.8% | -27.9% | -22.8% | -22.4% | -38.9% | +66.5% | -20.1% | +28.0% | -19.6% |
| SPY | -54.8% | -18.4% | -13.0% | -18.7% | -33.4% | +57.4% | -24.1% | +57.6% | -18.6% |

Per year, preset: 2007 -3%, 2008 -29%, 2009 +13%, 2010 +9%, 2011 -18%, 2012 +34%, 2013 +57%, 2014 +14%, 2015 -3%, 2016 +33%, 2017 +10%, 2018 -13%, 2019 +13%, 2020 +56%, 2021 -2%, 2022 -16%, 2023 +19%, 2024 +6%, 2025 +46%, 2026 +3%

## C. French 12 industries since 1926 (independent long check)

12 industries, 1926 to 2026. Market = all US stocks (French). 0.10% a side.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| L6 s0 top 3 abs | 12.2% | 0.79 | -73.1% | 16% | 59% | 964 (10/yr) | 90% | 1928-2026 |
| L6 s0 top 3 none | 12.6% | 0.73 | -83.7% | 18% | 60% | 1047 (11/yr) | 99% | 1928-2026 |
| L12 s1 top 3 none | 12.1% | 0.70 | -78.3% | 18% | 63% | 736 (7/yr) | 99% | 1928-2026 |
| L3 s0 top 3 none | 12.1% | 0.71 | -79.5% | 18% | 59% | 1495 (15/yr) | 100% | 1928-2026 |
| L1 s0 top 3 none | 11.6% | 0.69 | -82.4% | 18% | 60% | 2560 (26/yr) | 100% | 1928-2026 |
| control: all industries equal weight | 10.5% | 0.66 | -83.7% | 17% |  | 0 (0/yr) | 100% | 1928-2026 |
| US market | 10.0% | 0.62 | -84.1% | 17% |  | 0 (0/yr) | 99% | 1928-2026 |

Momentum pick minus equal weight, by decade (6 month lookback, no filter, points a year):

1930s +1.1, 1940s -0.4, 1950s +5.6, 1960s +7.4, 1970s +1.3, 1980s +0.4, 1990s +0.7, 2000s +3.2, 2010s -2.7, 2020s +2.4

## D. French 49 industries since 1926

43 industries, 1926 to 2026. Market = all US stocks (French). 0.10% a side.

| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |
|---|---|---|---|---|---|---|---|---|
| L6 s0 top 12 abs | 12.1% | 0.76 | -75.5% | 16% | 56% | 3671 (37/yr) | 95% | 1928-2026 |
| L6 s0 top 12 none | 12.5% | 0.71 | -84.2% | 18% | 58% | 3929 (40/yr) | 99% | 1928-2026 |
| L12 s1 top 12 none | 13.8% | 0.77 | -79.5% | 18% | 61% | 2664 (27/yr) | 99% | 1928-2026 |
| L3 s0 top 12 none | 11.9% | 0.69 | -86.7% | 18% | 57% | 5654 (57/yr) | 100% | 1928-2026 |
| L1 s0 top 12 none | 11.6% | 0.68 | -87.7% | 18% | 55% | 9913 (100/yr) | 100% | 1928-2026 |
| control: all industries equal weight | 10.7% | 0.66 | -85.4% | 17% |  | 0 (0/yr) | 100% | 1928-2026 |
| US market | 10.0% | 0.62 | -84.1% | 17% |  | 0 (0/yr) | 99% | 1928-2026 |

Momentum pick minus equal weight, by decade (6 month lookback, no filter, points a year):

1930s -3.6, 1940s -1.9, 1950s +3.1, 1960s +8.5, 1970s +4.7, 1980s -1.0, 1990s +2.2, 2000s +1.6, 2010s +0.1, 2020s +3.8

### Sector momentum preset: fit with the bot

Daily correlation: Daily dips +0.43, Swing +0.43, IBS (SPY) +0.57, Overnight (QQQ) +0.50, QQQ momentum -0.02, Options wheel +0.69, Pension +0.24, Whole bot +0.69, SPY +0.72.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 12.9% | 1.45 | -11.1% |
| bot 90% + this 10% | 12.5% | 1.36 | -13.0% |
| bot 80% + this 20% | 12.2% | 1.26 | -14.9% |

Same years (2016-01 to 2026-12). The 10% is taken pro rata from the other sleeves.

### Industry momentum preset: fit with the bot

Daily correlation: Daily dips +0.37, Swing +0.43, IBS (SPY) +0.44, Overnight (QQQ) +0.42, QQQ momentum -0.03, Options wheel +0.53, Pension +0.19, Whole bot +0.60, SPY +0.65.

| | CAGR | Sharpe | worst drop |
|---|---|---|---|
| bot as is | 12.9% | 1.45 | -11.1% |
| bot 90% + this 10% | 13.1% | 1.33 | -13.9% |
| bot 80% + this 20% | 13.2% | 1.19 | -16.7% |

Same years (2016-01 to 2026-12). The 10% is taken pro rata from the other sleeves.

