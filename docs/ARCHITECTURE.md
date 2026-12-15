# Architecture

Last reviewed: 2026-12-06 at commit `e7b8583`. Update this file whenever a decision in `docs/DECISIONS.md` changes the design.

Both Alpaca accounts are **paper**. This repo is fully independent of the Kalshi bot: no shared code, keys, servers or data.

## Components

| Program | Runs on | Entry point | Account | Strategies |
|---|---|---|---|---|
| GitHub bot loop | GitHub Actions `bot.yml` | `scripts/loop.sh` → `bot.py` every 5 min | paper 1 | daily, swing, calm/pension, crypto, options wheel, cash sweep |
| Day trading service | Oracle VM, systemd `alpaca-day` (`server/setup.sh`) | `server/main.py` | paper 1 | day (stocks in play), QQQ momentum, overnight, IBS |
| Account 2 loop | GitHub Actions `day2.yml` | `scripts/day2_loop.sh` → `server/main.py` with `BOT_PROFILE=day2` | paper 2 | day, momentum, SPY momentum, trend day |
| Pause | `pause.yml` | writes `data/PAUSE_STATE` (`running`/`paused`); bot reads it after `git pull`, server via `git fetch`; anything but `running` = paused | both | stops new entries, never exits; fails closed (A 2.2) |
| Research | `lab.yml`, `backtest.yml` | `backtest/*.py` | none (data only key of a separate empty paper account, A 3.1) | results as a 3 day run artifact, never committed (DECISIONS #36) |
| Tests | `tests.yml` | `pytest tests` | none | |

```
            GitHub (public repo)                         Oracle VM
  ┌─────────────────────────────────────┐     ┌──────────────────────────┐
  │ bot.yml loop ──commits data/──► main│──►  │ alpaca-day: server/main  │
  │ day2.yml loop      lab/backtest ──► │pull │ day, momo, overnight, IBS│
  └──────┬───────────────┬──────────────┘     └────────────┬─────────────┘
         │orders         │orders                           │orders, heartbeat
         ▼               ▼                                 ▼
   paper account 1   paper account 2                 paper account 1
```

Two programs trade paper account 1. They stay apart through client order id prefixes (`day-`, `momo-`, `overnight-`, `ibs-` on the server; strategy names on GitHub), separate symbol lists, the `day_today` rule, and the cash sweep keeping money in reserve for server strategies. There is no lock between them.

## Layers and where they live

| Layer | Code |
|---|---|
| Broker and market data client | `alpaca_api.py` |
| Signals (pure functions) | `strategies.py` (`daily_entry`, `swing_exit`, ...), `server/momentum.decide`, `server/overnight.range_position` |
| Strategy logic, sizing, orders | `strategies.py` functions; one class per server strategy |
| Portfolio and budgets | `bot.Ctx` (GitHub); `budget()` per server class |
| Risk | `Ctx.available`, checks inside each strategy, broker setting 1x margin and no shorting (account 1 only); every order (GitHub bot and server programs) passes `orders.py` → `risk.py` (log mode, A 2.1a and A 2.1b) |
| Persistence | `data/` in git (GitHub bot); none on the server (rebuilt from the broker) |
| Monitoring | `health.py`, `sheet_data.py`, `scripts/loop.sh` issues, server heartbeat in an Alpaca watchlist name |
| Configuration | `settings.py` (all rules and money shares) |

## Order path today

1. Strategy computes a signal and checks pause, money share, slots and open orders itself.
2. It calls `Ctx.buy/sell/close/option_order` (GitHub) or `api.submit_order/close_position` (server).
3. Client order id `<strategy>-<symbol>-<UTC time to the second>`; `close_position` has none.
4. POSTs are never retried on network errors; a timeout is logged as an error and not looked up.
5. Fills are read on the next GitHub run from Alpaca's FILL activities and labelled by owner, prefix, `OWNED` and `orders.csv`.

## Invariants to preserve

* No retry of order POSTs on network errors.
* GitHub bot orders go only through `orders.submit` / `orders.close`, and the server programs' (account 1 on Oracle, account 2 in `day2.yml`) through `orders.server_submit` / `orders.server_close` (test: no `submit_order` or `close_position` call outside `orders.py` and `alpaca_api.py`, no exceptions). On the server the gate reads positions, account and pause from the broker at each entry (money left = buying power: account 2 trades up to 2x; momentum's short side is a buy of the inverse fund) and writes `logs/risk_log_server.csv` (git-ignored, so `git pull` on the server never meets it) plus the program's own log. `risk.reasons` is pure and uses today's limits; orders that only reduce are exempt. `ENFORCE = False`: would-be blocks are logged to `data/risk_log.csv`, the order still goes out.
* A fill is recorded once: `fills.csv` keeps Alpaca's `fill_id` and `record_fills` skips ids already there; `state.json` is saved right after.
* Whole file rewrites (`state.json`, CSV header changes) go through `write_atomic` (temp file, then rename).
* `fills.csv` is raw: rows are only appended, never edited. Every reader goes through `fills_io.load_fills`, which takes the strategy from `orders.csv` when the bot logged the order under another strategy (the label as written stays in `strategy_recorded`).
* An unreadable `state.json` stops the run: no entries **and no exits** until a person restores it from git. Positions stay as they are; the server and account 2 are not affected.
* Paper account 1 only: 1x margin, no shorting at the broker (`bot.py` sets it once). Paper account 2 (day2 profile) uses up to 2x intraday and is flat by the close.
* Exits are never blocked by pause.
* The pause fails closed: only an exact `running` in `data/PAUSE_STATE`, read in the last 15 min, allows new entries (`bot.read_pause_state`, `server/switch.py`). `data/PAUSE_STATE` must always exist on `main`.
* Day trader sets `placed` before placing, so a failure never repeats the morning entries.
* Server strategies rebuild from broker state after a restart and never act on a stale bar.
* One GitHub bot run at a time (`concurrency: alpaca-bot`).
* No credentials in the repo; research never needs live credentials.
* Kalshi and Alpaca stay separate.

## Known weaknesses

See the audit of 2026-12-06 (project files) for the ranked list and roadmap. The main ones: the risk gate covers every order but only logs (ENFORCE off until A 2.1c); no lease between the two account 1 programs; timed out orders not reconciled; any push to `main` is deployed to the server.

## Data and timestamps

* Times in `data/*.csv` are UTC (`time_utc`), written without an offset. Trading decisions use `America/New_York`; crypto days use UTC.
* Live prices: Alpaca IEX latest trade near the close, SIP daily bars up to 16 minutes old. Backtests: Alpaca SIP history, cached outside the repo.
* `data/` is append only for `fills.csv`, `orders.csv`, `equity.csv`; other files are snapshots.
* `fills.csv` rows written before A 1.1 have an empty `fill_id`; known duplicates among them are listed in a derived file, never removed from the raw file.
