# Lab 7: sturdier swing (S&P 500 as it was each day)

| version | CAGR | worst drop | Sharpe | 2016 to 2022 | 2023 on | 2022 | bad luck 5% |
|---|---|---|---|---|---|---|---|
| live: 55/20, SPY filter on entries | 9.3% | -32.7% | 0.57 | 4.7% | 18.2% | -12.3% | -0.9% |
| + sell everything when SPY falls below its 200d avg | 10.9% | -27.6% | 0.67 | 7.0% | 18.5% | -7.7% | 1.1% |
| + stock's 50d avg above its 200d avg | 12.4% | -34.4% | 0.72 | 9.9% | 17.1% | -4.3% | 2.3% |
| + both | 14.1% | -30.9% | 0.83 | 11.2% | 19.6% | -5.0% | 4.0% |
| + 3 ATR trailing stop | 6.6% | -25.9% | 0.44 | 5.8% | 8.1% | -12.2% | -2.2% |
| + SPY exit and 3 ATR stop | 10.2% | -21.2% | 0.64 | 8.4% | 13.6% | -8.9% | 1.2% |
| 20 slots instead of 10 | 8.5% | -25.9% | 0.59 | 5.0% | 15.1% | -18.3% | 0.4% |
| 20 slots + SPY exit | 10.2% | -23.8% | 0.70 | 7.1% | 16.0% | -11.4% | 2.5% |
