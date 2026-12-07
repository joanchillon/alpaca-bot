"""
FROZEN for the paper test from 2026-12-03 (git tag paper-test-v1) until the 2026-12-16 review:
only bug fixes, no rule or money share changes.

Every rule the bot follows, in one place. Change numbers here, not in the code.

Each strategy trades its own list of symbols so the bot always knows which
strategy owns a position. A symbol must not appear in two lists.
"""

# Share of total account value each strategy may use. Must add up to 1.0 or less.
# DRAFT for the Dec 16 review, NOT decided (branch claude/review-1216-retire-sleeves): the Quant Validator proposes
# retiring every sleeve without a proven edge and keeping IBS; Joan chose on Dec 7 to retire crypto too. Retired = 0 here: no new entries; what is
# held leaves by its own exit rules (calm/pension SPY is sold at the next end of day run). Previous shares in the
# comments. Account 2 (BOT_PROFILE=day2, below) is not changed by this draft.
ALLOC = {
    "day": 0.0,          # was 0.10. Stocks in play breakouts, on the Oracle server (server/daytrader.py).
                         # Unproven: 1 minute backtest ranged -15% to +5% a year; a paper experiment
    "momo": 0.0,         # was 0.15. QQQ intraday momentum, on the Oracle server (server/momentum.py).
                         # Backtest 2019-2026 with ETF costs: about +6%/yr, worst drop -11%
    "daily": 0.0,        # was 0.14
    "swing": 0.0,        # was 0.19
    "crypto": 0.0,       # was 0.10 (Joan, Dec 7: retire the Turtle crypto on Dec 16 without testing it)
    "options": 0.0,      # was 0.10 (wheel: no new puts; open options and assigned shares run off)
    "calm": 0.0,         # was 0.12. SPY sleeve: pension month end buying (all 12%) and calm after the storm (3%)
    "ibs": 0.10,         # IBS mean reversion on the S&P 500 (server/ibs.py), lab 9 (Dec 3)
    "overnight": 0.0,    # QQQM/IWM overnight: borrows the day + momo money, which is now 0, so it stops buying too,
                         # which is idle every night (server/overnight.py). No money of its own.
}

# No leverage: the bot sets the account to 1x margin (cash only) and no shorting.
NO_LEVERAGE = True

# ---------------------------------------------------------------- day trading
# Opening range breakout on liquid stocks: buy when price closes above the
# first 15 minutes' high, stop at the range low, target 2x the risk.
# Everything is sold before the close, nothing is held overnight.
DAY_UNIVERSE = ["AAPL", "NVDA", "TSLA", "AMD", "META", "AMZN", "MSFT", "GOOGL"]
DAY_MAX_POSITIONS = 3          # old GitHub day trader only (not used); the server picks 10 (server/daytrader.py TOP_N)
DAY_RISK_PCT = 0.01          # most a single day trade may lose, as a share of the day budget
DAY_TARGET_R = 2.0           # take profit at this many times the risk
DAY_MIN_RANGE = 0.003        # skip if the opening range is narrower than 0.3%
DAY_MAX_RANGE = 0.03         # or wider than 3%
DAY_MAX_EXTENSION = 0.01     # don't chase: skip if already 1% above the range high
DAY_ENTRY_START = (9, 45)    # New York time
DAY_ENTRY_END = (14, 30)
DAY_EXIT_AT = (15, 45)

# ---------------------------------------------------------------- daily
# Connors RSI(2) dip buying on large US stocks (Dec 2026 backtest, 2016-2026):
# buy when RSI(2) < 5, the stock is above its 200 day average and SPY is above
# its 200 day average; sell when it closes above its 5 day average. 10 slots,
# lowest RSI first. No stop and no time limit (both tested worse).
LARGE = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "BRK.B", "AVGO", "TSLA", "LLY", "JPM", "V", "UNH",
         "XOM", "MA", "JNJ", "PG", "HD", "COST", "ABBV", "MRK", "CVX", "ORCL", "WMT", "PEP",
         "CRM", "NFLX", "AMD", "ADBE", "TMO", "LIN", "MCD", "ACN", "ABT", "DHR", "INTU",
         "QCOM", "TXN", "PM", "IBM", "GE", "CAT", "AMGN", "DIS", "NOW", "ISRG", "AMAT", "CMCSA",
         "UBER", "NEE", "SPGI", "GS", "LOW", "UNP", "RTX", "HON", "BKNG", "COP", "BLK", "SYK",
         "MS", "ELV", "PLD", "MDT", "C", "SCHW", "LMT", "DE", "TJX", "ADP", "BA", "GILD", "MMC", "CB",
         "SBUX", "MDLZ", "BMY", "MU", "PANW", "ADI", "SO", "DUK", "MO", "CVS", "ZTS", "FDX", "TGT",
         "USB", "GM", "PYPL", "EMR", "NKE", "MMM", "AXP", "KLAC", "LRCX", "REGN", "VRTX", "CI", "BX",
         "INTC", "PFE", "VZ", "F"]
DAILY_UNIVERSE = LARGE
DAILY_MAX_POSITIONS = 10
DAILY_SPY_MAX_ABOVE = 0.12   # lab 6b: skip new dip buys when SPY is 12%+ above its 200 day average (10 to 15% all helped)
DAILY_RSI_BUY = 5
DAILY_MAX_HOLD_DAYS = 0      # 0 = no time limit
DAILY_STOP = 0               # 0 = no stop
DAILY_SPY_FILTER = True

# ---------------------------------------------------------------- swing
# Turtle style trend following on the same large stocks: buy a 55 day closing
# high while SPY is above its 200 day average, sell on a 20 day closing low.
# 10 slots, strongest 3 month momentum first.
SWING_UNIVERSE = LARGE
SWING_MAX_POSITIONS = 10
SWING_ENTRY_DAYS = 55
SWING_EXIT_DAYS = 20
SWING_ATR_STOP = 0           # 0 = off (tested worse)
SWING_SPY_FILTER = True
# Lab 7 (S&P 500 as it was each day, 2016-2026): 14.1%/yr instead of 9.3%, Sharpe 0.83 vs 0.57, better before and
# after 2023, 2022 -5% instead of -12%, with these two classic trend rules:
SWING_STOCK_TREND = True     # only buy stocks whose 50 day average is above their 200 day average
SWING_SPY_EXIT = True        # sell every swing position when SPY closes below its 200 day average

# Daily and swing decisions are made once a day, near the close (New York time).
EOD_WINDOW = ((15, 25), (15, 40))    # ends before the server's closing orders (15:45 to 15:48) and the 15:52 sweep

# ---------------------------------------------------------------- crypto
# Turtle rule on daily closes (UTC days): buy when a coin closes above its
# highest close of the last 20 days, sell when it closes below its lowest
# close of the last 10 days. (Backtest Dec 2026: hourly rules lost money to
# Alpaca's 0.25% fees; this one made money in and out of sample.)
CRYPTO_UNIVERSE = ["BTC/USD", "ETH/USD", "SOL/USD"]
CRYPTO_ENTRY_DAYS = 20
CRYPTO_EXIT_DAYS = 10
# Crash buying (lab round 3): leveraged crypto traders get force liquidated in sharp drops and the
# buyers on the other side earn the bounce. A coin down 8%+ in 4 hours: buy one slot, sell 48 hours later
# (or keep it if the Turtle rule turns it into a trend position). 2021-2026, entry at the next hour,
# after 0.6% fees: +3.9% a trade, 55 trades, same before and after 2023, every threshold 7% to 10% worked.
CRASH_DROP = -0.08
CRASH_HOURS = 4
CRASH_HOLD_HOURS = 48

# ---------------------------------------------------------------- options
# The wheel: sell cash secured puts; if assigned, sell covered calls on the
# shares. Buy back early once 50% of the premium is earned.
# F, INTC, PFE and VZ were dropped: their real option prices (2024-2026) paid less than the backtest assumed.
WHEEL_UNIVERSE = ["SOFI", "BAC", "T", "KO", "CSCO", "WFC"]
WHEEL_MIN_DTE = 21
WHEEL_MAX_DTE = 45
WHEEL_PUT_DELTA = 0.25
WHEEL_CALL_DELTA = 0.30
WHEEL_TAKE_PROFIT = 0.50
WHEEL_MIN_BID = 0.05
WHEEL_WINDOW = ((10, 0), (15, 30))

# ---------------------------------------------------------------- calm after the storm (lab, Dec 2026)
# Hold SPY for 20 trading days once markets calm down after a volatility storm:
# a storm = SPY's 20 day volatility was in its top 20% of the past year at some point
# in the last 30 days; calm = the last 5 days' volatility under 60% of the 20 day volatility.
# Backtest 2016-2026: 8.6%/yr invested only a third of the time, worst drop -19%,
# 6.7%/yr before 2023 and 12.1%/yr after. Rules were fixed before testing.
CALM_SYMBOL = "SPY"
CALM_RATIO = 0.6
CALM_HOLD_DAYS = 20
CALM_SPIKE_PCTL = 0.8
CALM_LOOKBACK = 30

# Pension rebalancing (lab round 3): when bonds (TLT) beat stocks (SPY) by 2%+ so far in the month,
# big funds must buy stocks before month end to get back to their mix. With 4 trading days left,
# hold SPY until the last day's close. Uses the calm money (idle about two thirds of the time).
# 2016-2026: SPY gained 1.23% on average in those 4 days (1.28% before 2023, 1.11% after) vs
# -0.09% when stocks had beaten bonds. 3.2%/yr invested only 5% of the time.
PENSION_ON = False   # was True (Dec 16 draft: retired with calm)
PENSION_DAYS_LEFT = 4
PENSION_GAP = 0.02
# Lab round 4 (Dec 3): pension held up from 2002 on (75 months, SPY +1.5% in those 4 days, almost surely not luck),
# calm after the storm only made 4.3%/yr from 1994 and lost in 2000 to 2002 and 2008. So pension gets the whole
# SPY sleeve and calm keeps a small part of the account.
PENSION_SHARE = 0.12
CALM_SHARE = 0.03

# ---------------------------------------------------------------- cash sweep
# About half the account is cash at any time (pension waits for month end, dips and swing have empty slots).
# Cash beyond what the always-ready strategies need (day trading, QQQ momentum, overnight, crypto, options:
# their full shares plus 3%) goes into SGOV, a 0 to 3 month Treasury bill ETF that pays about the T-bill rate.
# It is sold back whenever a strategy needs the money. Moves only when the gap is over 3% of the account.
SWEEP_ON = True
SWEEP_SYMBOL = "SGOV"
SWEEP_KEEP_FOR = ("day", "momo", "crypto", "options", "ibs")
SWEEP_BUFFER = 0.03
SWEEP_STEP = 0.03
SWEEP_WINDOW = ((15, 52), (15, 58))
# Crisis sleeve on the idle cash (lab round 5): on the first sweep of each month, of the idle money, 1/6 goes into
# each of these that beat T-bills over the last 126 trading days; the rest stays in SGOV. These are the things
# that tend to rise in a crash (bonds, gold, the dollar, commodities, inverse S&P). 2007-2026: +26.5% in 2008,
# +7.7% in 2022, about 2%/yr in normal years; the whole bot 12.0%/yr instead of 11.5%, smaller drops.
CRISIS_ON = True
CRISIS_ASSETS = ["TLT", "IEF", "GLD", "UUP", "SH", "DBC"]
CRISIS_LOOKBACK = 126
CRISIS_BENCH = "BIL"

# ---------------------------------------------------------------- IBS mean reversion (lab 9, Dec 3)
# A famous published rule ("internal bar strength"): buy the S&P 500 at the close when it closes near the day's low,
# sell at a close near the day's high. Signal from SPY at 15:45, trades IVV (SPY is the pension sleeve's).
IBS_SIGNAL = "SPY"
IBS_BUY = "IVV"
IBS_BUY_BELOW = 0.2
IBS_SELL_ABOVE = 0.8

# ---------------------------------------------------------------- overnight (lab, Dec 2026)
# At 15:45 New York time, if QQQ (bought as QQQM) or IWM sits in the bottom 25% of the day's
# range, buy it at the close and sell at the next open. Uses the day trading money (idle at night).
# Backtest: the bottom 25% days earned about 6%/yr while invested only a fifth of the time;
# days that closed strong earned almost nothing. Same pattern in QQQ, SPY and IWM, before and after 2023.
OVERNIGHT_ON = True
OVERNIGHT_SYMBOLS = {"QQQM": "QQQ", "IWM": "IWM"}    # what we buy: what we read the signal from
OVERNIGHT_WEAK = None      # None = every night. Lab round 4: from the 1990s on, holding every night beat
                           # only after weak closes (QQQ 8.0% vs 4.1%/yr, Sharpe 0.62 vs 0.56). Was 0.25.
OVERNIGHT_FUNDED_BY = ("day", "momo")
# Lab round 5: only hold overnight while SPY is above its 200 day average. From the 1990s: QQQ worst drop -22%
# instead of -36%, same return; it sat out 2008.
OVERNIGHT_SPY_FILTER = True
# Lab 6b: size by where the day closed. Full size when the signal fund closes in the bottom 25% of its day's
# range, half size otherwise. 2001-2026 (QQQ+IWM): Sharpe 1.25 vs 1.10 (better before and after 2012),
# worst drop -12.9% vs -20.8%; uses 63% of the money on average.
OVERNIGHT_FULL_BELOW = 0.25
OVERNIGHT_ELSE_SIZE = 0.5


# ================================================================ second paper account: day trading only
# Runs from GitHub (workflow "Day trading account") with its own keys and BOT_PROFILE=day2.
# Day trading only: stocks in play and QQQ momentum, plus extra ideas for data (SPY momentum, gap fade on DIA,
# lunch dip on IWM, afternoon breakout on XLK). Up to 2x the money during the day, always flat by the close,
# so no overnight borrowing. Everything else off. The main account is unaffected.
import os as _os
if _os.environ.get("BOT_PROFILE") == "day2":
    ALLOC = {k: 0.0 for k in ALLOC}
    # Up to 2x the money (the account's limit), weighted to what the backtests support: QQQ momentum most,
    # then afternoon trend day and stocks in play; SPY momentum small. Gap fade, lunch dip and afternoon
    # breakout lost money in the backtests, so they are off (set a share here to collect data on them again).
    ALLOC.update({"day": 0.5, "momo": 0.8, "trend": 0.4, "spym": 0.3, "gap": 0.0, "lunch": 0.0, "pmbo": 0.0})
    OVERNIGHT_ON = False
    SWEEP_ON = False
    CRISIS_ON = False
    PENSION_ON = False
