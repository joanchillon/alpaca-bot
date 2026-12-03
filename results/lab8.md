# Lab 8: VIX patterns for bets and option selling (1993 on, cut 2015)

Option prices are modelled from the VIX (+10% for put skew), so treat levels as rough; the comparisons between conditions are the point. Each row averages one trade per day (overlapping).

## A. Selling a 1 month SPY put 5% below the price
### Return per trade on the cash set aside (21 trading days)

| condition | days before 2015 | avg before | win before | worst before | days 2015 on | avg after | win after | worst after |
|---|---|---|---|---|---|---|---|---|
| every day | 5438 | 0.49% | 93% | -24.6% | 2977 | 0.37% | 94% | -28.7% |
| VIX well above recent real volatility (ratio > 1.3) | 2802 | 0.46% | 95% | -13.8% | 1565 | 0.39% | 96% | -18.9% |
| VIX near real volatility (ratio < 1.0) | 762 | 0.70% | 89% | -24.6% | 438 | 0.69% | 89% | -12.8% |
| VIX in its top 20% of the year | 1203 | 0.91% | 93% | -24.6% | 577 | 0.95% | 94% | -28.7% |
| VIX in its bottom 20% of the year | 1452 | 0.27% | 93% | -11.7% | 809 | 0.27% | 98% | -3.6% |
| SPY above 200d avg | 3952 | 0.45% | 96% | -11.7% | 2474 | 0.25% | 95% | -28.7% |
| SPY below 200d avg | 1486 | 0.59% | 86% | -24.6% | 503 | 0.94% | 87% | -10.7% |
| VIX term structure normal (VIX < VIX3M) | 1798 | 0.40% | 93% | -21.2% | 2755 | 0.30% | 94% | -28.7% |
| VIX term structure inverted (VIX > VIX3M) | 333 | 0.80% | 89% | -24.6% | 220 | 1.21% | 93% | -18.9% |
| ratio > 1.3 and SPY above 200d and term normal | 929 | 0.38% | 95% | -7.7% | 1416 | 0.38% | 97% | -4.3% |
| VIX just jumped 20%+ today | 53 | 0.93% | 91% | -10.0% | 70 | 0.80% | 91% | -18.9% |
| VIX 20%+ above its 10 day average | 136 | 1.23% | 95% | -12.4% | 160 | 0.74% | 91% | -18.9% |

## B. What SPY did next
### SPY return over the next 5 trading days

| condition | days before 2015 | avg before | win before | worst before | days 2015 on | avg after | win after | worst after |
|---|---|---|---|---|---|---|---|---|
| every day | 5438 | 0.21% | 57% | -19.8% | 2993 | 0.27% | 61% | -18.0% |
| VIX jumped 20%+ today | 53 | 1.18% | 70% | -6.0% | 72 | 0.04% | 62% | -18.0% |
| VIX above 30 | 545 | 0.40% | 57% | -19.8% | 159 | 1.27% | 65% | -18.0% |
| VIX above 40 | 167 | 0.75% | 57% | -19.8% | 40 | 1.84% | 70% | -14.5% |
| VIX in its top 10% of the year | 737 | 0.67% | 64% | -19.8% | 349 | 0.62% | 63% | -18.0% |
| term structure inverted (VIX > VIX3M) | 333 | 0.19% | 57% | -19.8% | 229 | 0.99% | 65% | -18.0% |
| VIX 20%+ above its 10 day avg | 136 | 1.32% | 72% | -18.9% | 164 | 0.42% | 68% | -18.0% |
| VIX in its bottom 10% of the year | 910 | -0.03% | 54% | -6.7% | 509 | 0.25% | 61% | -4.7% |
| VIX below 13 | 970 | 0.19% | 59% | -5.4% | 532 | 0.21% | 62% | -5.9% |

### SPY return over the next 20 trading days

| condition | days before 2015 | avg before | win before | worst before | days 2015 on | avg after | win after | worst after |
|---|---|---|---|---|---|---|---|---|
| every day | 5438 | 0.81% | 64% | -29.4% | 2978 | 1.10% | 68% | -31.0% |
| VIX jumped 20%+ today | 53 | 0.36% | 64% | -24.6% | 70 | 1.18% | 66% | -30.4% |
| VIX above 30 | 545 | 1.71% | 66% | -28.0% | 158 | 5.30% | 86% | -20.9% |
| VIX above 40 | 167 | 1.69% | 57% | -24.6% | 40 | 8.16% | 90% | -16.1% |
| VIX in its top 10% of the year | 737 | 1.77% | 67% | -28.0% | 340 | 2.41% | 70% | -30.4% |
| term structure inverted (VIX > VIX3M) | 333 | 0.61% | 64% | -29.4% | 220 | 3.14% | 72% | -30.4% |
| VIX 20%+ above its 10 day avg | 136 | 1.85% | 74% | -24.6% | 160 | 1.15% | 68% | -30.4% |
| VIX in its bottom 10% of the year | 910 | 0.10% | 59% | -11.9% | 509 | 1.27% | 73% | -6.8% |
| VIX below 13 | 970 | 0.85% | 69% | -7.3% | 532 | 0.85% | 71% | -9.6% |

## C. As strategies (one position at a time, ETF costs)

| strategy | CAGR | worst drop | Sharpe | before 2015 | 2015 on | time invested |
|---|---|---|---|---|---|---|
| buy SPY 20 days after VIX jumps 20%+ | 1.7% | -38.6% | 0.20 | 0.7% | 3.5% | 21% |
| buy SPY 20 days when term structure inverts | 1.8% | -47.4% | 0.22 | 0.9% | 3.4% | 21% |
| buy SPY 20 days when VIX tops 30 | 4.0% | -28.7% | 0.41 | 3.1% | 5.7% | 14% |
| buy SPY 5 days after VIX jumps 20%+ | 1.2% | -30.9% | 0.19 | 2.1% | -0.4% | 7% |
| put selling: sell a put every month | 6.0% | -14.7% | 1.36 | 6.4% | 5.0% | 100% of months |
| put selling: only when VIX > real vol x1.3 | 3.3% | -4.7% | 1.49 | 3.4% | 3.1% | 53% of months |
| put selling: only when SPY above 200d | 3.7% | -13.0% | 1.30 | 4.3% | 2.7% | 77% of months |
| put selling: only when both | 2.6% | -4.1% | 1.55 | 2.5% | 2.9% | 47% of months |
