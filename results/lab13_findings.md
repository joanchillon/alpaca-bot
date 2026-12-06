# Lab 13 findings: QQQ momentum and IBS out of sample (Dec 6 2026)

Research only, nothing live changed. Code `backtest/lab13.py`, full tables `results/lab13.md`, daily returns `results/daily_lab13.csv`.
Live rules were tested as they are, with no tuning.

## QQQ intraday momentum: not validated

* **It depends on costs.** At 0.5 bp a side (the assumption the earlier mix used) it makes 7.4%/yr. At 1 bp it makes 5.0%. At 2 bp it makes 0.2%, and at 3 bp it loses 4.3%. If the PSQ leg pays 3 bp (PSQ is a small fund with a wider spread), the result falls to 2.1%/yr with t 1.0.
* **It weakened after publication.** From June 2024 on, at 1 bp, it made 1.1%/yr (Sharpe 0.17, t 0.3). Before that it made 5 to 8%/yr.
* **It fails on other funds.** The same rule at 1 bp: SPY -0.7%/yr, IWM -5.9%, DIA -4.9%. QQQ is the only fund where it works, which points to a lucky choice of fund rather than a general effect.
* **Its gains are concentrated.** Most of the profit came in 2018, 2022 and 2023, in stormy markets and with SPY below its 200 day average. In calm and normal markets it earns roughly nothing.
* **Settings are not the problem.** Nearby settings give similar results (Sharpe 0.3 to 0.76), so the live settings are not a lucky peak. The weakness is in costs and timing.

Verdict: it still diversifies (correlation with SPY about 0), but the after-publication edge is not statistically distinguishable from zero. Whether it is worth keeping depends on real fill costs, which paper fills cannot measure. The backtest also fills at the 5 minute bar close, while the live bot decides after that bar closes, which is a further unmodelled cost.

## IBS mean reversion: holds up

* **It worked after publication.** SPY from 2014 on made 11.6%/yr (t 3.5), compared with 12.7% before 2014.
* **It works on funds it was never chosen on.** All 14 funds tested were positive with t of 2.2 or more over the full history. From 2014 on, 12 of 14 had t of 1.9 or more; the exceptions were XLE and TLT.
* **The settings are not a lucky peak.** Neighbouring thresholds from 2014 on give Sharpe 0.81 to 1.11, and 0.2/0.8 sits in the middle.
* **The live version costs something.** Deciding at 15:45 instead of the close costs about 1.4%/yr on SPY since 2016 (9.3% instead of 10.7%). Buying the next open would cost more (7.7%). 2 bp costs reduce it by under 1%/yr.
* **It does best when markets are rough.** It makes most of its money in stormy markets and when SPY is below its 200 day average.
* **QQQ as the IBS fund.** With the live 15:45 signal, IBS on QQQ made 15.5%/yr (Sharpe 0.99) against 9.3% on SPY, since 2016. Over 1994 to 2026 its worst drop was -55% against -26% for SPY. This is a candidate only.

## Together

Half momentum and half IBS, 2016 on: 7.6%/yr, worst drop -7.8%, Sharpe 1.02. That is better than either alone (0.67 and 0.82). From June 2024 on it made only 3.0%/yr (Sharpe 0.40), mainly because momentum has faded.

## Suggestions for the Dec 16 review (need Joan's approval; nothing changed)

1. Measure momentum's real costs from live fills against the quote at decision time (QQQ and PSQ separately). Keep it only if the round trip is well under 2 bp a side.
2. Keep IBS. If more money moves into a sleeve, IBS has the strongest evidence.
