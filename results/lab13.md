# Lab 13: out of sample checks of QQQ momentum and IBS

Run 2026-12-06 17:15 UTC. CAGR, worst drop and Sharpe on the sleeve's own money; t = t statistic of the mean daily return (about 2 or more is the usual bar).

## 1. QQQ intraday momentum (live rules: 14 day noise band, checks every 30 min, 2% vol target, short via PSQ)

5 minute history from: {'QQQ': datetime.date(2016, 1, 4), 'SPY': datetime.date(2016, 1, 4), 'IWM': datetime.date(2016, 1, 4), 'DIA': datetime.date(2016, 1, 4)}.

### Costs and time periods (QQQ)

| version | CAGR | worst drop | Sharpe | t | before 2019 | 2019 to May 2024 | June 2024 on (after publication) |
|---|---|---|---|---|---|---|---|
| no costs | 10.0% | -9.5% | 1.22 | 4.0 | 13.1% (Sharpe 1.60, t 2.8) | 10.1% (Sharpe 1.28, t 3.0) | 6.0% (Sharpe 0.71, t 1.1) |
| 0.5 bp a side (used in the mix so far) | 7.4% | -11.2% | 0.93 | 3.1 | 10.4% (Sharpe 1.30, t 2.2) | 7.6% (Sharpe 0.99, t 2.3) | 3.5% (Sharpe 0.44, t 0.7) |
| 1 bp a side | 5.0% | -12.8% | 0.64 | 2.1 | 7.8% (Sharpe 0.99, t 1.7) | 5.2% (Sharpe 0.69, t 1.6) | 1.1% (Sharpe 0.17, t 0.3) |
| 2 bp a side (older run) | 0.2% | -17.1% | 0.07 | 0.2 | 2.8% (Sharpe 0.38, t 0.7) | 0.6% (Sharpe 0.11, t 0.3) | -3.5% (Sharpe -0.36, t -0.6) |
| 3 bp a side | -4.3% | -41.3% | -0.50 | -1.6 | -2.0% (Sharpe -0.21, t -0.4) | -3.9% (Sharpe -0.46, t -1.1) | -8.0% (Sharpe -0.89, t -1.4) |
| 1 bp a side, PSQ leg 3 bp | 2.1% | -14.9% | 0.30 | 1.0 | 4.9% (Sharpe 0.64, t 1.1) | 2.3% (Sharpe 0.33, t 0.8) | -1.6% (Sharpe -0.14, t -0.2) |
| long only, 1 bp | 2.7% | -8.0% | 0.55 | 1.8 | 2.0% (Sharpe 0.47, t 0.8) | 4.7% (Sharpe 0.94, t 2.2) | -0.6% (Sharpe -0.06, t -0.1) |
| short side only (PSQ), 1 bp | 2.2% | -10.2% | 0.38 | 1.2 | 5.8% (Sharpe 0.88, t 1.5) | 0.5% (Sharpe 0.11, t 0.3) | 1.7% (Sharpe 0.29, t 0.5) |

### Per year (QQQ, 1 bp a side)

|   year |   trades | avg trade   | win rate   | sleeve return   |
|-------:|---------:|:------------|:-----------|:----------------|
|   2016 |      230 | -0.01%      | 35%        | -2.5%           |
|   2017 |      252 | -0.01%      | 33%        | -2.5%           |
|   2018 |      238 | 0.117%      | 41%        | 31.9%           |
|   2019 |      230 | -0.018%     | 35%        | -4.5%           |
|   2020 |      223 | 0.039%      | 39%        | 7.5%            |
|   2021 |      230 | 0.007%      | 41%        | 1.3%            |
|   2022 |      252 | 0.049%      | 38%        | 12.8%           |
|   2023 |      227 | 0.045%      | 43%        | 10.6%           |
|   2024 |      230 | 0.021%      | 40%        | 4.6%            |
|   2025 |      242 | -0.01%      | 34%        | -3.3%           |
|   2026 |      223 | 0.016%      | 36%        | 3.1%            |

### Same rule on other funds (1 bp a side; not chosen on these)

| fund | CAGR | worst drop | Sharpe | t | before 2019 | 2019 to May 2024 | June 2024 on |
|---|---|---|---|---|---|---|---|
| SPY | -0.7% | -13.4% | -0.08 | -0.3 | -0.4% (Sharpe -0.03, t -0.1) | -1.0% (Sharpe -0.12, t -0.3) | -0.5% (Sharpe -0.05, t -0.1) |
| IWM | -5.9% | -57.0% | -0.69 | -2.3 | 3.2% (Sharpe 0.45, t 0.8) | -11.1% (Sharpe -1.29, t -3.0) | -4.6% (Sharpe -0.56, t -0.9) |
| DIA | -4.9% | -45.4% | -0.75 | -2.5 | -2.6% (Sharpe -0.39, t -0.7) | -5.9% (Sharpe -0.88, t -2.0) | -5.5% (Sharpe -0.88, t -1.4) |

### Neighbouring settings (QQQ, 1 bp a side)

| lookback days | band x0.8 | band x1.0 (live) | band x1.2 |
|---|---|---|---|
| 10 | 3.1% / Sharpe 0.39 | 3.7% / Sharpe 0.48 | 4.6% / Sharpe 0.66 |
| 14 (live) | 2.4% / Sharpe 0.31 | 5.0% / Sharpe 0.64 | 5.5% / Sharpe 0.76 |
| 20 | 2.8% / Sharpe 0.35 | 5.2% / Sharpe 0.65 | 5.3% / Sharpe 0.73 |
| 30 | 2.9% / Sharpe 0.37 | 5.5% / Sharpe 0.69 | 5.0% / Sharpe 0.69 |

Block bootstrap (QQQ, 1 bp): 5% worst case 1.1%/yr, median 4.9%, chance of a losing history 1%.

### Regimes (QQQ, 1 bp; regime known at the previous close)

| strategy | calm | normal | stormy | SPY above 200d | SPY below 200d |
|---|---|---|---|---|---|
| QQQ momentum | 5.5%/yr (t 1.5) | -2.3%/yr (t -0.6) | 14.2%/yr (t 2.5) | 2.8%/yr (t 1.2) | 13.4%/yr (t 1.9) |

## 2. IBS mean reversion (live: buy when the day's close is in the bottom 20% of its range, sell above 80%)

### Long history, signal and fill at the close, 0.5 bp a side (later rows test places it was not chosen on)

| fund | CAGR | worst drop | Sharpe | t | before 2014 | 2014 on (after publication) | 2020 on | buy and hold 2014 on |
|---|---|---|---|---|---|---|---|---|
| SPY | 12.3% | -26.1% | 0.93 | 5.3 | 12.7% (t 4.0) | 11.6% (t 3.5) | 18.0% (t 3.3) | 13.2% |
| QQQ | 14.7% | -54.7% | 0.79 | 4.1 | 12.9% (t 2.4) | 16.7% (t 3.9) | 26.0% (t 3.7) | 18.0% |
| IWM | 10.7% | -28.7% | 0.70 | 3.6 | 13.5% (t 2.9) | 7.9% (t 2.2) | 11.6% (t 1.9) | 8.4% |
| DIA | 11.2% | -25.2% | 0.86 | 4.6 | 12.5% (t 3.5) | 9.7% (t 3.0) | 15.9% (t 3.0) | 11.3% |
| EFA | 11.3% | -32.0% | 0.83 | 4.1 | 15.0% (t 3.3) | 7.9% (t 2.6) | 11.9% (t 2.4) | 6.3% |
| EWJ | 15.2% | -24.5% | 1.01 | 5.6 | 20.5% (t 4.9) | 8.2% (t 2.6) | 9.8% (t 2.0) | 6.9% |
| EWG | 13.0% | -36.4% | 0.78 | 4.3 | 15.6% (t 3.5) | 9.6% (t 2.6) | 12.7% (t 2.1) | 4.3% |
| EWU | 13.7% | -45.1% | 0.93 | 5.1 | 18.9% (t 4.7) | 6.9% (t 2.2) | 11.7% (t 2.3) | 5.1% |
| XLK | 14.9% | -47.9% | 0.82 | 4.3 | 11.1% (t 2.3) | 19.5% (t 4.2) | 26.9% (t 3.4) | 20.0% |
| XLF | 13.3% | -67.2% | 0.71 | 3.8 | 13.5% (t 2.5) | 13.0% (t 3.3) | 22.4% (t 3.4) | 11.4% |
| XLE | 10.0% | -44.3% | 0.58 | 3.0 | 14.5% (t 3.0) | 5.0% (t 1.2) | 9.4% (t 1.3) | 6.6% |
| XLV | 7.9% | -38.0% | 0.67 | 3.5 | 7.6% (t 2.3) | 8.2% (t 2.8) | 9.2% (t 2.1) | 11.6% |
| TLT | 5.6% | -17.3% | 0.60 | 3.0 | 6.4% (t 2.4) | 4.9% (t 1.9) | 3.2% (t 0.9) | 0.9% |
| GLD | 5.2% | -32.1% | 0.47 | 2.2 | 0.1% (t 0.2) | 9.0% (t 3.0) | 11.4% (t 2.5) | 8.8% |

### Rolling 5 year Sharpe of SPY IBS (close version)

1999: 1.3 | 2000: 1.1 | 2001: 1.0 | 2002: 0.57 | 2003: 0.44 | 2004: 0.54 | 2005: 0.54 | 2006: 0.63 | 2007: 1.35 | 2008: 1.01 | 2009: 1.09 | 2010: 1.11 | 2011: 1.01 | 2012: 0.94 | 2013: 0.99 | 2014: 0.94 | 2015: 0.86 | 2016: 1.09 | 2017: 1.28 | 2018: 0.4 | 2019: 0.37 | 2020: 1.02 | 2021: 1.07 | 2022: 1.13 | 2023: 1.52 | 2024: 1.44 | 2025: 1.1 | 2026: 0.96

### Live version: signal at 15:45 from 5 minute bars, fill at the close (2016 on)

| fund | version | CAGR | worst drop | Sharpe | t | 2016 to 2019 | 2020 on |
|---|---|---|---|---|---|---|---|
| SPY | close signal, 0.5 bp | 10.7% | -21.3% | 0.90 | 3.0 | 3.0% | 15.5% |
| SPY | 15:45 signal, 0.5 bp | 9.3% | -15.9% | 0.80 | 2.6 | 4.9% | 11.9% |
| SPY | 15:45 signal, 2 bp | 8.4% | -16.5% | 0.74 | 2.4 | 4.2% | 10.9% |
| SPY | 15:45 signal, bought next open | 7.7% | -16.1% | 0.68 | 2.2 | 4.3% | 9.8% |
| QQQ | close signal, 0.5 bp | 19.2% | -15.3% | 1.20 | 4.0 | 8.4% | 25.8% |
| QQQ | 15:45 signal, 0.5 bp | 15.5% | -15.3% | 0.99 | 3.3 | 10.8% | 18.3% |
| QQQ | 15:45 signal, 2 bp | 14.5% | -15.8% | 0.94 | 3.1 | 10.0% | 17.2% |
| QQQ | 15:45 signal, bought next open | 14.8% | -12.4% | 0.97 | 3.2 | 11.0% | 17.0% |
| IWM | close signal, 0.5 bp | 8.7% | -28.5% | 0.64 | 2.1 | 6.5% | 10.0% |
| IWM | 15:45 signal, 0.5 bp | 3.8% | -33.9% | 0.33 | 1.1 | 3.6% | 4.0% |
| IWM | 15:45 signal, 2 bp | 3.0% | -35.0% | 0.27 | 0.9 | 2.8% | 3.1% |
| IWM | 15:45 signal, bought next open | 1.9% | -32.6% | 0.20 | 0.7 | 0.2% | 2.9% |
| DIA | close signal, 0.5 bp | 10.8% | -16.6% | 0.91 | 3.0 | 3.8% | 15.0% |
| DIA | 15:45 signal, 0.5 bp | 9.2% | -14.4% | 0.79 | 2.6 | 6.4% | 10.9% |
| DIA | 15:45 signal, 2 bp | 8.4% | -14.7% | 0.73 | 2.4 | 5.7% | 9.9% |
| DIA | 15:45 signal, bought next open | 8.2% | -18.9% | 0.72 | 2.4 | 4.6% | 10.3% |

### IBS thresholds around the live 0.2 / 0.8 (SPY, close version, 2014 on only)

| buy below \ sell above | 0.7 | 0.8 | 0.9 |
|---|---|---|---|
| 0.1 | 8.4% / 0.87 | 10.0% / 0.98 | 12.5% / 1.09 |
| 0.2 | 10.5% / 0.94 | 11.6% / 0.99 | 14.9% / 1.11 |
| 0.3 | 9.9% / 0.83 | 10.1% / 0.81 | 12.1% / 0.87 |

### Regimes (1994 on for IBS, 2016 on for momentum)

| strategy | calm | normal | stormy | SPY above 200d | SPY below 200d |
|---|---|---|---|---|---|
| IBS SPY (close) | 6.0%/yr (t 2.6) | 8.6%/yr (t 2.3) | 22.2%/yr (t 4.1) | 7.1%/yr (t 3.9) | 30.8%/yr (t 3.8) |
| QQQ momentum 1 bp | 2.9%/yr (t 0.9) | -0.8%/yr (t -0.2) | 13.0%/yr (t 2.4) | 2.5%/yr (t 1.1) | 18.6%/yr (t 2.0) |

## 3. The two together (half each, 2016 on, IBS live 15:45 version, momentum 1 bp)

Correlation of daily returns: 0.07; momentum vs SPY -0.04, IBS vs SPY 0.69.

| | CAGR | worst drop | Sharpe | t |
|---|---|---|---|---|
| momentum alone | 5.2% | -12.8% | 0.67 | 2.2 |
| IBS alone | 9.5% | -15.9% | 0.82 | 2.7 |
| half each | 7.6% | -7.8% | 1.02 | 3.3 |
| half each, June 2024 on | 3.0% | -7.8% | 0.40 | 0.6 |
| SPY | 15.1% | -33.7% | 0.88 | 2.9 |

