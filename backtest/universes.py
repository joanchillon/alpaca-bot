"""
Symbol lists for backtests. Note: these are today's large companies, so the past results are
somewhat flattered (survivorship bias: companies that shrank or vanished aren't in the list).
"""

SPY = ["SPY"]

ETFS = ["SPY", "QQQ", "IWM", "DIA", "XLF", "XLE", "XLK", "XLV", "XLI", "XLY", "XLP", "XLU",
        "XLB", "XLRE", "SMH", "EFA", "EEM", "TLT", "GLD", "IEF"]

# roughly the S&P 100
LARGE = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "BRK.B", "AVGO", "TSLA", "LLY", "JPM", "V", "UNH",
         "XOM", "MA", "JNJ", "PG", "HD", "COST", "ABBV", "MRK", "CVX", "ORCL", "WMT", "BAC", "KO", "PEP",
         "CRM", "NFLX", "AMD", "ADBE", "TMO", "LIN", "MCD", "ACN", "CSCO", "ABT", "WFC", "DHR", "INTU",
         "QCOM", "TXN", "PM", "IBM", "GE", "CAT", "AMGN", "VZ", "DIS", "NOW", "ISRG", "AMAT", "CMCSA",
         "UBER", "PFE", "NEE", "SPGI", "GS", "LOW", "T", "UNP", "RTX", "HON", "BKNG", "COP", "BLK", "SYK",
         "MS", "ELV", "PLD", "MDT", "C", "SCHW", "LMT", "DE", "TJX", "ADP", "BA", "GILD", "MMC", "CB",
         "SBUX", "MDLZ", "BMY", "MU", "INTC", "PANW", "ADI", "SO", "DUK", "MO", "CVS", "ZTS", "FDX", "TGT",
         "USB", "GM", "F", "PYPL", "EMR", "NKE", "MMM", "AXP", "KLAC", "LRCX", "REGN", "VRTX", "CI", "BX"]

# day trading: the large list plus popular high volume names (where 'stocks in play' show up most)
ORB = sorted(set(LARGE + ["PLTR", "COIN", "MSTR", "SMCI", "SHOP", "SNOW", "RIVN", "SOFI", "MARA", "RIOT",
                          "ROKU", "HOOD", "AFRM", "UPST", "DKNG", "CVNA", "NIO", "BABA", "SQ", "ZM", "CRWD",
                          "NET", "DDOG", "MRNA", "ENPH", "LCID", "AAL", "CCL", "DAL", "UAL", "WBD", "PARA",
                          "SNAP", "PINS", "ABNB", "DASH", "LULU", "TTD", "ARM", "APP", "CELH", "ON", "MRVL"]))

DAY_BOT = ["AAPL", "NVDA", "TSLA", "AMD", "META", "AMZN", "MSFT", "GOOGL"]

CRYPTO = ["BTC/USD", "ETH/USD", "SOL/USD"]

WHEEL = ["F", "SOFI", "BAC", "T", "INTC", "PFE", "KO", "VZ", "CSCO", "WFC"]
