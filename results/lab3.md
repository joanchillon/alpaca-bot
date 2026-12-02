# Lab round 3: be on the other side of forced trades

Run 2026-12-02 19:45 UTC

## A. Tax loss sellers (mid Dec to mid Jan)

| test | years | avg return | SPY same days | beat SPY | before 2023 | 2023 on |
|---|---|---|---|---|---|---|
| 10 worst big stocks of the year | 9 | 3.20% | 1.44% | 56% | 5.41% vs 1.96% | -1.21% vs 0.40% |
| 10 best big stocks (contrast) | 9 | 4.94% | 1.44% | 78% | 4.18% vs 1.96% | 6.45% vs 0.40% |
| 10 worst popular/volatile stocks | 9 | 3.72% | 1.44% | 56% | 8.24% vs 1.96% | -5.33% vs 0.40% |
| 10 worst popular, down 30%+ | 9 | 3.16% | 1.44% | 44% | 9.32% vs 1.96% | -9.14% vs 0.40% |
| 10 worst big, buy Dec 20 | 9 | 4.57% | 2.42% | 78% | 6.81% vs 3.16% | 0.08% vs 0.93% |
| 10 worst popular, hold to Jan 31 | 9 | 4.02% | 2.35% | 33% | 10.22% vs 2.71% | -8.37% vs 1.62% |

## B. Pension month end rebalancing

SPY minus TLT return so far in the month, 4 days before month end; what SPY did next.

| stocks vs bonds this month | months | SPY last 4 days | SPY first 3 days next month |
|---|---|---|---|
| bonds won by 2%+ | 29 | 1.23% | 0.22% |
| about even | 39 | 0.24% | 0.21% |
| stocks won by 2%+ | 61 | -0.09% | 0.54% |
| before 2023: bonds won / stocks won | | 1.28% / -0.13% | |
| 2023 on: bonds won / stocks won | | 1.11% / 0.01% | |

## Strategies

| test | CAGR | worst drop | Sharpe | CAGR before 2023 | CAGR 2023 on | invested | trades/yr |
|---|---|---|---|---|---|---|---|
| B: hold SPY last 4 days when bonds beat stocks 2%+ | 3.2% | -9.8% | 0.70 | 3.5% | 2.5% | 5% | 3 |
| C: short volatility (SVXY) hold | 1.1% | -95.2% | 0.39 | -6.6% | 16.6% | 99% | 0 |
| C: short volatility (SVXY) spy_trend | -4.3% | -93.9% | 0.25 | -11.5% | 9.9% | 78% | 2 |
| C: short volatility (SVXY) calm | -3.8% | -63.9% | -0.04 | -7.3% | 2.8% | 52% | 9 |
| C: short volatility (SVXY) own_trend | 6.8% | -47.8% | 0.38 | 6.8% | 6.7% | 70% | 8 |
| C: short volatility (SVXY) after_spike | 6.9% | -35.7% | 0.44 | 5.1% | 10.1% | 32% | 2 |
| D: SPY down 1.0%+ day, hold overnight | 1.7% | -16.6% | 0.30 | 1.7% | 1.7% | 11% | 28 |
| D: SPY down 1.5%+ day, hold overnight | 1.1% | -14.8% | 0.22 | 1.6% | 0.1% | 6% | 16 |
| D: SPY down 2.0%+ day, hold overnight | 1.9% | -7.9% | 0.43 | 2.6% | 0.7% | 3% | 9 |
| D: SPY up 1%+ day, hold overnight (contrast) | -2.8% | -31.2% | -0.44 | -4.7% | 0.8% | 13% | 32 |
| D: QQQ down 1.0%+ day, hold overnight | 3.5% | -16.3% | 0.46 | 2.3% | 5.6% | 16% | 41 |
| D: QQQ down 1.5%+ day, hold overnight | 2.2% | -16.2% | 0.33 | 1.3% | 3.7% | 10% | 26 |
| D: QQQ down 2.0%+ day, hold overnight | 1.5% | -16.5% | 0.26 | 1.7% | 1.0% | 6% | 16 |
| D: QQQ up 1%+ day, hold overnight (contrast) | -0.3% | -25.8% | -0.01 | -2.0% | 2.8% | 20% | 49 |
| D: IWM down 1.0%+ day, hold overnight | 2.2% | -19.4% | 0.31 | 1.6% | 3.3% | 18% | 45 |
| D: IWM down 1.5%+ day, hold overnight | -0.4% | -24.2% | -0.02 | 0.1% | -1.3% | 11% | 27 |
| D: IWM down 2.0%+ day, hold overnight | -0.5% | -22.2% | -0.06 | 0.6% | -2.5% | 6% | 14 |
| D: IWM up 1%+ day, hold overnight (contrast) | 2.6% | -20.0% | 0.36 | 2.1% | 3.4% | 21% | 52 |
| E: SPY only in option expiration week | -1.2% | -32.3% | -0.11 | -2.4% | 1.0% | 28% | 12 |
| E: SPY only the week after expiration | 4.8% | -23.2% | 0.61 | 4.0% | 6.3% | 28% | 12 |
| E: SPY only quarterly expiration week | -1.6% | -24.4% | -0.24 | -3.5% | 1.8% | 9% | 4 |
| SPY buy and hold | 14.3% | -33.8% | 0.85 | 11.5% | 19.6% | 100% | 0 |
