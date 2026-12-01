"""
Every rule the bot follows, in one place. Change numbers here, not in the code.

Each strategy trades its own list of symbols so the bot always knows which
strategy owns a position. A symbol must not appear in two lists.
"""

# Share of total account value each strategy may use. Must add up to 1.0 or less.
ALLOC = {
    "day": 0.25,
    "daily": 0.20,
    "swing": 0.25,
    "crypto": 0.15,
    "options": 0.15,
}

# No leverage: the bot sets the account to 1x margin (cash only) and no shorting.
NO_LEVERAGE = True

# ---------------------------------------------------------------- day trading
# Opening range breakout on liquid stocks: buy when price closes above the
# first 15 minutes' high, stop at the range low, target 2x the risk.
# Everything is sold before the close, nothing is held overnight.
DAY_UNIVERSE = ["AAPL", "NVDA", "TSLA", "AMD", "META", "AMZN", "MSFT", "GOOGL"]
DAY_MAX_POSITIONS = 3
DAY_RISK_PCT = 0.01          # most a single day trade may lose, as a share of the day budget
DAY_TARGET_R = 2.0           # take profit at this many times the risk
DAY_MIN_RANGE = 0.003        # skip if the opening range is narrower than 0.3%
DAY_MAX_RANGE = 0.03         # or wider than 3%
DAY_MAX_EXTENSION = 0.01     # don't chase: skip if already 1% above the range high
DAY_ENTRY_START = (9, 45)    # New York time
DAY_ENTRY_END = (14, 30)
DAY_EXIT_AT = (15, 45)

# ---------------------------------------------------------------- daily
# Buy sharp 1 to 2 day dips in ETFs that are in a long term uptrend (RSI(2)
# below 10, price above the 200 day average). Sell on the bounce.
DAILY_UNIVERSE = ["SPY", "QQQ", "IWM", "DIA", "XLF", "XLE", "XLK", "XLV", "XLI", "XLY", "XLP", "XLU"]
DAILY_MAX_POSITIONS = 4
DAILY_RSI_BUY = 10
DAILY_MAX_HOLD_DAYS = 7
DAILY_STOP = 0.10            # emergency exit if down 10% from entry

# ---------------------------------------------------------------- swing
# Trend following: buy a 55 day closing high when the 50 day average is above
# the 200 day average. Exit on a 20 day low or a 3x ATR trailing stop.
SWING_UNIVERSE = ["JPM", "COST", "LLY", "AVGO", "NFLX", "CAT", "UNH", "HD", "V", "MA",
                  "ORCL", "CRM", "WMT", "XOM", "GE", "ADBE", "TMO", "ISRG", "NOW", "UBER"]
SWING_MAX_POSITIONS = 5
SWING_ENTRY_DAYS = 55
SWING_EXIT_DAYS = 20
SWING_ATR_STOP = 3.0

# Daily and swing decisions are made once a day, near the close (New York time).
EOD_WINDOW = ((15, 30), (15, 55))

# ---------------------------------------------------------------- crypto
# Turtle rule on daily closes (UTC days): buy when a coin closes above its
# highest close of the last 20 days, sell when it closes below its lowest
# close of the last 10 days. (Backtest Dec 2026: hourly rules lost money to
# Alpaca's 0.25% fees; this one made money in and out of sample.)
CRYPTO_UNIVERSE = ["BTC/USD", "ETH/USD", "SOL/USD"]
CRYPTO_ENTRY_DAYS = 20
CRYPTO_EXIT_DAYS = 10

# ---------------------------------------------------------------- options
# The wheel: sell cash secured puts; if assigned, sell covered calls on the
# shares. Buy back early once 50% of the premium is earned.
WHEEL_UNIVERSE = ["F", "SOFI", "BAC", "T", "INTC", "PFE", "KO", "VZ", "CSCO", "WFC"]
WHEEL_MIN_DTE = 21
WHEEL_MAX_DTE = 45
WHEEL_PUT_DELTA = 0.25
WHEEL_CALL_DELTA = 0.30
WHEEL_TAKE_PROFIT = 0.50
WHEEL_MIN_BID = 0.05
WHEEL_WINDOW = ((10, 0), (15, 30))
