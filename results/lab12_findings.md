# Alpaca edge research, Dec 6 2026 (lab 12 and 12b)

Research only. Nothing live was changed. Branch `claude/project-thread-m9510g`.
Code: `backtest/lab12.py` (runs on GitHub Actions with Alpaca data), `backtest/lab12b.py` (runs offline from saved lab returns).
Raw tables: `results/lab12.md`, `results/lab12b.txt`, `results/daily_lab12.csv`.

## Bottom line

1. No new stock signal passed. Momentum, low volatility, short term reversal and their combinations, on the S&P 500 as it was each day (2017 to Nov 2026, 20 stocks, monthly, 0.05% a side), did not beat SPY on a risk adjusted basis. No alpha t statistic reached 2 except one cash timing variant, and every deflated Sharpe was 16% or less (95% is the bar).
2. Combining signals did not help at the stock level. The three signals are fairly independent (active return correlations -0.36 to 0.05), but the combined score did worse than momentum alone and worse than random picks.
3. Combining the bot's sleeves does help, but only as risk reduction. 2019 to Nov 2026 the sleeves at live weights made 6.8%/yr, worst drop -6.3%, Sharpe 1.18. SPY scaled down to the same risk made 5.6%/yr, worst drop -12.5%, Sharpe 0.98. So about +1.2%/yr over a fair benchmark, with half the drawdown. Plain SPY made 11.9%/yr: the bot earns less in absolute terms because its beta is only 0.25.
4. Volatility management of SPY lowers drawdowns but is not a return edge. Against SPY held at the same average exposure it gave 0.7%/yr less return for a small Sharpe gain (0.73 vs 0.66, 1995 to 2026). Its main value is cutting the worst drop (2010 on: -17.6% vs -30.1%).
5. Crypto Turtle rule beats simply holding the coins on risk, not clearly on return: 12.1%/yr, worst drop -41%, Sharpe 0.55, vs holding 9.9%, -76%, 0.45 (2021 to 2026). Alpha t = 1.2, so not proven.

## Details

### Stock factors (top 100 most traded S&P 500 members at the time), 2017 to Nov 2026

| strategy | CAGR | worst drop | Sharpe | alpha/yr vs SPY | t | beta | vs equal weight universe |
|---|---|---|---|---|---|---|---|
| SPY | 14.4% | -33.8% | 0.84 | | | 1.00 | |
| all 100 equally (benchmark) | 15.4% | -33.7% | 0.83 | | | 1.04 | 0 |
| random 20 (50 draws) | 14.2% | -34.2% | 0.77 | -0.8% | -0.5 | 1.06 | -1.0% |
| momentum 12-1 | 19.0% | -43.3% | 0.73 | 3.0% | 0.5 | 1.26 | +5.6% |
| low volatility | 10.9% | -27.6% | 0.80 | 2.2% | 0.8 | 0.61 | -4.9% |
| low volatility + SPY 200d filter | 9.2% | -14.7% | 0.96 | 5.7% | 2.1 | 0.24 | -7.0% |
| 1 month reversal | 10.5% | -43.9% | 0.50 | -5.2% | -1.0 | 1.26 | -2.4% |
| combo of all three | 11.3% | -34.6% | 0.62 | -1.6% | -0.5 | 0.96 | -3.4% |
| momentum + low vol | 12.4% | -30.9% | 0.80 | 1.6% | 0.6 | 0.76 | -3.2% |

Momentum's extra return is mostly extra market exposure (beta 1.26) and comes with a deeper drop. On all 500 members it made less than the equal weight universe in 2016 to 2020. The low vol plus trend filter row is the only one with t over 2, but it is one of about 80 ideas tried across the labs, its deflated Sharpe is 16%, and its edge is sitting in cash during bad markets (beta 0.24), which the bot already does through other sleeves.

Look ahead and cost checks: buying a day later changed results by under 2%/yr in either direction; tripling costs to 0.15% a side cost about 0.5 to 2%/yr. Neither changes any conclusion.

### Which sleeves earn their place (2019 to Nov 2026, from saved lab returns)

Removing one sleeve at a time and spreading its money over the rest, Sharpe of the whole (1.18 with all):
without dips 1.20, without swing 1.22, without pension 1.16, without calm 1.15, without overnight 1.13, without IBS 1.09, without QQQ momentum 1.06, without wheel 1.18.
So dips and swing slightly lower the bot's risk adjusted return; QQQ momentum and IBS add the most, momentum because it is uncorrelated with everything (correlation with SPY -0.01).
Caveat: the momentum series uses the lower cost assumption in `daily_intraday.csv`; an earlier higher cost run showed it near zero. This should be verified before relying on it.

### Caveats

* 2016 has no factor trades (one year of volatility history needed), so tables start in 2017.
* Ten years of data, one market regime dominated by large tech. Factor results are known to vary by decade.
* T-bill interest before mid 2007 is set to zero in 12b, which slightly penalises the cash holding variants.

## Suggested next steps (need Joan's approval; nothing changed)

* At the Dec 16 paper review, consider moving money from daily dips (weakest sleeve, deflated Sharpe 2%) to the sleeves that add the most diversification, rather than adding new stock signals.
* Re-run QQQ momentum with the live cost and fill assumptions to confirm it really is the best diversifier.
