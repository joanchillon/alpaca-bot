# Lab 18: swing settings stability (research only)

Run 2026-12-04 22:32 UTC.

the live rules (S&P 500 members as they were, 100 most traded, SPY filter, stock 50 day average
above 200 day, sell all when SPY is below its 200 day average, fills at the close, 0.05% a side)
over a wider grid, then:
  1. Sharpe and CAGR for every setting (is 55/20 on a plateau or a peak?)
  2. the same grid without the trend rules (how much do the trend rules matter?)
  3. walk forward with 1, 2 and 3 year look backs, and a "plateau" pick (best average of the
     setting and its neighbours) instead of the single best
  4. first half vs second half: do the best settings of 2016 to 2020 stay good in 2021 to 2026?
  5. year by year rank of the live setting

## 1. Every setting with the live trend rules (2016 to 2026)

5 slots (Sharpe / CAGR):

|           | exit 10     | exit 20      | exit 30      | exit 50      |
|:----------|:------------|:-------------|:-------------|:-------------|
| entry 20  | 0.22 / 2.5% |              |              |              |
| entry 40  | 0.38 / 5.8% | 0.63 / 10.4% | 0.60 / 10.7% |              |
| entry 55  | 0.43 / 7.0% | 0.65 / 11.1% | 0.58 / 10.2% | 0.68 / 13.3% |
| entry 70  | 0.41 / 6.6% | 0.63 / 11.2% | 0.59 / 10.9% | 0.67 / 13.3% |
| entry 100 | 0.46 / 7.7% | 0.56 / 9.9%  | 0.44 / 7.4%  | 0.66 / 13.0% |

10 slots (Sharpe / CAGR):

|           | exit 10      | exit 20      | exit 30      | exit 50      |
|:----------|:-------------|:-------------|:-------------|:-------------|
| entry 20  | 0.63 / 9.5%  |              |              |              |
| entry 40  | 0.61 / 9.2%  | 0.86 / 14.8% | 0.65 / 10.7% |              |
| entry 55  | 0.65 / 10.1% | 0.83 / 14.1% | 0.68 / 11.5% | 0.75 / 13.2% |
| entry 70  | 0.63 / 9.7%  | 0.85 / 14.9% | 0.67 / 11.4% | 0.76 / 13.7% |
| entry 100 | 0.57 / 8.5%  | 0.78 / 13.2% | 0.61 / 10.1% | 0.65 / 11.5% |

15 slots (Sharpe / CAGR):

|           | exit 10      | exit 20      | exit 30      | exit 50      |
|:----------|:-------------|:-------------|:-------------|:-------------|
| entry 20  | 0.62 / 8.7%  |              |              |              |
| entry 40  | 0.72 / 10.2% | 0.84 / 12.7% | 0.76 / 12.3% |              |
| entry 55  | 0.68 / 9.4%  | 0.81 / 12.6% | 0.76 / 12.2% | 0.78 / 13.0% |
| entry 70  | 0.67 / 9.1%  | 0.76 / 11.8% | 0.80 / 13.3% | 0.80 / 13.6% |
| entry 100 | 0.67 / 9.1%  | 0.74 / 11.5% | 0.77 / 12.5% | 0.76 / 12.8% |

Live 55/20 with 10 slots: Sharpe 0.83, CAGR 14.1%, worst drop -30.9%, 625 trades. Rank 4 of 48; grid median Sharpe 0.67, worst 0.22, best 0.86 (40/20 k10 trend).

## 2. Same grid without the trend rules (10 slots)

|           | exit 10     | exit 20      | exit 30      | exit 50     |
|:----------|:------------|:-------------|:-------------|:------------|
| entry 20  | 0.41 / 5.7% |              |              |             |
| entry 40  | 0.48 / 7.0% | 0.55 / 8.8%  | 0.58 / 10.1% |             |
| entry 55  | 0.40 / 5.7% | 0.57 / 9.3%  | 0.53 / 9.0%  | 0.52 / 8.5% |
| entry 70  | 0.31 / 4.0% | 0.60 / 10.0% | 0.46 / 7.3%  | 0.48 / 7.7% |
| entry 100 | 0.50 / 7.5% | 0.75 / 13.3% | 0.49 / 7.8%  | 0.50 / 8.0% |

Trend rules change the Sharpe by +0.22 on the median setting (range +0.03 to +0.32); they help in 100% of settings.

## 3. Walk forward with the live trend rules

| method | years | CAGR | Sharpe | worst drop | picks |
|---|---|---|---|---|---|
| best of previous 1 yr | 2017 on | 9.5% | 0.55 | -30.3% | 2017: 55/50 k15; 2018: 40/20 k10; 2019: 55/50 k5; 2020: 100/50 k5; 2021: 100/50 k15; 2022: 55/20 k15; 2023: 40/10 k5; 2024: 55/50 k5; 2025: 55/20 k5; 2026: 40/20 k5 |
| plateau pick, previous 1 yr | 2017 on | 6.5% | 0.41 | -36.2% | 2017: 70/50 k15; 2018: 100/10 k15; 2019: 20/10 k15; 2020: 70/50 k15; 2021: 100/50 k15; 2022: 20/10 k15; 2023: 20/10 k5; 2024: 55/50 k5; 2025: 100/30 k15; 2026: 55/50 k5 |
| fixed live 55/20 k10 | 2017 on | 13.6% | 0.78 | -30.9% | |
| average of all 48 settings | 2017 on | 10.5% | 0.66 | -31.3% | |
| best of previous 2 yr | 2018 on | 7.4% | 0.45 | -32.1% | 2018: 40/20 k10; 2019: 20/10 k10; 2020: 100/50 k5; 2021: 100/50 k15; 2022: 40/10 k15; 2023: 40/10 k10; 2024: 55/50 k5; 2025: 55/50 k5; 2026: 55/20 k5 |
| plateau pick, previous 2 yr | 2018 on | 7.4% | 0.47 | -30.6% | 2018: 100/10 k15; 2019: 20/10 k15; 2020: 20/10 k15; 2021: 100/50 k15; 2022: 20/10 k15; 2023: 20/10 k15; 2024: 40/30 k5; 2025: 70/50 k10; 2026: 40/30 k10 |
| fixed live 55/20 k10 | 2018 on | 12.3% | 0.70 | -30.9% | |
| average of all 48 settings | 2018 on | 9.7% | 0.60 | -31.3% | |
| best of previous 3 yr | 2019 on | 7.3% | 0.43 | -36.2% | 2019: 20/10 k10; 2020: 55/50 k15; 2021: 100/50 k15; 2022: 40/10 k15; 2023: 40/10 k15; 2024: 40/30 k5; 2025: 55/50 k5; 2026: 55/50 k5 |
| plateau pick, previous 3 yr | 2019 on | 6.4% | 0.39 | -36.2% | 2019: 20/10 k15; 2020: 20/10 k15; 2021: 100/50 k15; 2022: 20/10 k15; 2023: 20/10 k15; 2024: 40/30 k5; 2025: 40/30 k5; 2026: 55/50 k5 |
| fixed live 55/20 k10 | 2019 on | 14.0% | 0.76 | -30.9% | |
| average of all 48 settings | 2019 on | 11.0% | 0.65 | -31.3% | |

## 4. Do 2016 to 2020 winners stay winners in 2021 to 2026?

Rank correlation of Sharpe between the halves: +0.09 (1 = same order, 0 = no relation).

| setting | Sharpe 2016 to 2020 | rank | Sharpe 2021 on | rank |
|---|---|---|---|---|
| 100/50 k15 trend | 1.27 | 1 | 0.53 | 35 |
| 70/50 k15 trend | 1.26 | 2 | 0.59 | 26 |
| 55/50 k15 trend | 1.25 | 3 | 0.56 | 30 |
| 40/20 k10 trend | 1.20 | 4 | 0.76 | 4 |
| 20/10 k10 trend | 1.19 | 5 | 0.38 | 44 |
| 55/20 k10 trend | 1.12 | 8 | 0.74 | 6 |

## 5. The live setting year by year

| year | live 55/20 k10 | rank of 48 | grid median | best setting that year | SPY |
|---|---|---|---|---|---|
| 2016 | +19.4% | 12 | +18.4% | 20/10 k5 (+21%) | +13.0% |
| 2017 | +25.6% | 3 | +20.0% | 20/10 k10 (+26%) | +21.7% |
| 2018 | +0.1% | 26 | +0.7% | 55/50 k5 (+18%) | -5.0% |
| 2019 | +12.9% | 15 | +10.1% | 100/50 k5 (+27%) | +31.1% |
| 2020 | +11.7% | 23 | +10.7% | 100/50 k15 (+20%) | +18.5% |
| 2021 | +16.6% | 32 | +18.6% | 55/20 k15 (+27%) | +28.6% |
| 2022 | -5.0% | 19 | -6.3% | 40/10 k5 (+5%) | -18.2% |
| 2023 | +8.3% | 24 | +8.2% | 55/50 k5 (+34%) | +26.2% |
| 2024 | +21.2% | 9 | +14.6% | 55/20 k5 (+31%) | +24.9% |
| 2025 | +16.5% | 15 | +13.8% | 70/30 k5 (+33%) | +17.7% |
| 2026 | +31.7% | 7 | +22.3% | 40/20 k10 (+39%) | +8.3% |

Luck check on the live setting: bootstrap 5% worst case 4.0%/yr, median 13.9%, chance of losing money 1%; deflated Sharpe 1% (after about 454 ideas tried).

