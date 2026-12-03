# Lab 10: more day trading strategies (5 minute bars, 2019 on, cut 2023)

| strategy | fund | CAGR | worst drop | Sharpe | before 2023 | 2023 on | trade days | win rate |
|---|---|---|---|---|---|---|---|---|
| A. 5 min opening range, long and short | QQQ | 1.7% | -15.9% | 0.21 | 3.5% | -0.1% | 100% | 24% |
| A. 5 min opening range, long and short | SPY | -3.1% | -29.1% | -0.40 | -1.4% | -4.9% | 99% | 20% |
| A. 5 min opening range, long and short | IWM | -4.5% | -36.6% | -0.37 | -0.9% | -8.1% | 99% | 25% |
| A2. 5 min opening range, long only | QQQ | 2.8% | -9.7% | 0.37 | 5.2% | 0.4% | 50% | 26% |
| A2. 5 min opening range, long only | SPY | 0.8% | -11.8% | 0.17 | 3.5% | -2.0% | 50% | 22% |
| A2. 5 min opening range, long only | IWM | -1.5% | -23.6% | -0.16 | 2.0% | -5.0% | 49% | 24% |
| B. 30 min opening range breakout | QQQ | 5.0% | -31.4% | 0.43 | 2.0% | 8.1% | 100% | 47% |
| B. 30 min opening range breakout | SPY | -0.5% | -33.8% | 0.00 | -1.6% | 0.6% | 100% | 42% |
| B. 30 min opening range breakout | IWM | -2.0% | -49.1% | -0.08 | -5.4% | 1.6% | 99% | 47% |
| C. VWAP trend, every 5 min | QQQ | -6.1% | -52.2% | -0.27 | 4.9% | -16.0% | 100% | 49% |
| C. VWAP trend, every 5 min | SPY | -13.0% | -70.1% | -0.93 | -14.3% | -11.8% | 100% | 47% |
| C. VWAP trend, every 5 min | IWM | -25.6% | -91.6% | -1.39 | -31.9% | -18.7% | 100% | 47% |
| C2. VWAP trend, every 30 min | QQQ | 4.5% | -30.0% | 0.34 | 18.4% | -7.9% | 100% | 52% |
| C2. VWAP trend, every 30 min | SPY | -2.4% | -31.1% | -0.10 | 0.8% | -5.6% | 100% | 50% |
| C2. VWAP trend, every 30 min | IWM | -13.4% | -74.2% | -0.68 | -13.6% | -13.3% | 100% | 49% |
| C3. VWAP trend, long only, every 30 min | QQQ | 6.4% | -14.4% | 0.58 | 13.6% | -0.3% | 96% | 46% |
| C3. VWAP trend, long only, every 30 min | SPY | 1.5% | -11.8% | 0.21 | 3.9% | -0.8% | 96% | 44% |
| C3. VWAP trend, long only, every 30 min | IWM | -8.1% | -56.0% | -0.59 | -8.5% | -7.6% | 95% | 40% |
| E. afternoon trend day (1% and VWAP by 13:00) | QQQ | 3.0% | -15.0% | 0.43 | 3.5% | 2.4% | 20% | 56% |
| E. afternoon trend day (1% and VWAP by 13:00) | SPY | 1.6% | -13.0% | 0.30 | 0.1% | 3.1% | 10% | 56% |
| E. afternoon trend day (1% and VWAP by 13:00) | IWM | -1.3% | -15.8% | -0.19 | -0.1% | -2.5% | 26% | 49% |
| E2. afternoon trend day (0.5%) | QQQ | 5.9% | -15.5% | 0.68 | 9.0% | 2.8% | 47% | 56% |
| E2. afternoon trend day (0.5%) | SPY | 0.3% | -16.7% | 0.08 | -0.9% | 1.6% | 33% | 52% |
| E2. afternoon trend day (0.5%) | IWM | -0.9% | -21.9% | -0.08 | 1.3% | -3.2% | 52% | 50% |

Correlation with QQQ momentum (live): C3. VWAP trend, long only, every 30 min | QQQ: 0.31, E2. afternoon trend day (0.5%) | QQQ: 0.45
