# Decision log

One entry per design decision. Newest first. Status is Accepted, Proposed or Superseded. Do not reverse an Accepted decision without a new entry approved by Joan.

| # | Date | Decision | Status | Evidence |
|---|---|---|---|---|
| 25 | 2026-12-07 | Lease PR 1, how decision #22 is built (log mode). Lease, so only one copy of each program trades an account: `data/LEASE` names the installation allowed per role (`server-main`, `server-day2`, `bot-main`), moved only with `lease.yml` and Joan's yes. The server makes a random installation id once, outside the repo clone (`~/.alpaca-install-id`; `github-actions` on Actions), reads the lease in the pause's `git fetch`, and tags its heartbeat `@<install>.<process>`; a different tag written after its own = a second copy (D!). PR 1 is log mode: heartbeat flags L?/L!/D!, issues `lease-other` and `dup-server`, nothing blocked; `server-main=pending` until the id is known. PR 2 (after Dec 16, Joan's yes): blocking and deterministic client order ids | Proposed (this PR) | roadmap A 2.3; audit R3 (two programs on account 1, no lock); plan `A2.3_lease.md` v2 (A + C + D) |
| 19 | 2026-12-07 | The server programs (`server/daytrader.py`, `extra.py`, `ibs.py`, `momentum.py`, `overnight.py`; account 1 and account 2) send orders only through `orders.server_submit` / `orders.server_close`, same `risk.py` rules in log mode. Context read from the broker at each entry (positions first: an exit needs nothing else; then account and pause), so it is never stale; money left = buying power (what the programs size against; account 2 up to 2x); overnight's cap = the day + momo money it borrows. Rows go to `logs/risk_log_server.csv`, git-ignored, never `data/` (a file there would stop the server's `git pull`) | Proposed (this PR) | roadmap A 2.1b; decision #18 |
| 18 | 2026-12-06 | One door for orders: `orders.py` (the only caller of `submit_order`/`close_position`) and a pure `risk.py` with today's limits (LIVE off, pause for entries, no shorting, cash left this run, per order cap = ALLOC x equity); exits exempt. Log mode first (`ENFORCE = False`, `data/risk_log.csv`); enforcing is A 2.1c with Joan's approval. GitHub bot paths now, server in A 2.1b | Proposed (this PR) | audit 2026-12-06, no central risk gate; roadmap A 2.1; plan `A2.1_A2.2.md` |
| 17 | 2026-12-06 | `fills.csv` is never rewritten: labels are corrected when reading (`fills_io.load_fills`, from `orders.csv`), and every reader goes through it; `relabel_fills` only counts. Rows rewritten by the old `relabel_fills` before this keep its label; the originals are in git history | Proposed (this PR) | standard "raw data is immutable"; plan `A1.x_relabel_sin_mutar.md` option A |
| 16 | 2026-12-06 | Research that needs no keys runs in `research-nokeys.yml` (no secrets) and saves to the separate branch `research-data`, never to `main`; its raw files are written once and never overwritten | Proposed (this PR) | momentum cost capture for the Dec 16 review; audit 2026-12-06 (results branch) |
| 15 | 2026-12-06 | Pause fails closed: `pause.yml` writes `data/PAUSE_STATE`; every program allows new entries only on an exact `running` (server: read via `git fetch`, under 15 min old). Exits never blocked. `PAUSED.flag` still pauses during the move | Proposed (this PR) | audit 2026-12-06, server pause fails open; roadmap A 2.2; plan `A2.1_A2.2.md` option A |
| 14 | 2026-12-06 | Fills carry Alpaca's fill id and are skipped if already in `fills.csv`; `state.json` is saved right after the fills; whole file rewrites are atomic (temp file and rename); an unreadable `state.json` stops the run, entries and exits, until a person restores it. One time schema migration: the `fill_id` column is added, empty, to the earlier rows, without changing any value; the copy before it is the last `bot run` commit before the merge (SHA noted in PR 10). Old duplicates are not edited: reports exclude them through a derived file | Proposed (this PR) | audit 2026-12-06, P1 and P2; roadmap A 1.1 |
| 13 | 2026-12-06 | Keep a runbook in `docs/RUNBOOK.md` (pause, restart, restore data, rebuild server, rotate keys) | Accepted | audit 2026-12-06, finding C1; roadmap A 0.2; PR 7, `b294acd` |
| 12 | 2026-12-06 | Keep a README at the repo root, and an architecture doc and this log in `docs/`; agents follow `AGENTS.md` | Accepted | audit 2026-12-06, finding C1; PR 6, `be12574` |
| 11 | 2026-12-06 | Fill labels come from the bot's own `orders.csv` first, because closes carry no strategy id | Accepted | PR 4, `b7cc374` |
| 10 | 2026-12-06 | Health loss check pairs fills with positions as they were at the start of the run | Accepted | PR 5, `42cf594` |
| 9 | 2026-12-03 | Rules and money shares frozen for the paper test until the Dec 16 review; only bug fixes | Accepted | `19b48cb` |
| 8 | 2026-12-03 | Second paper account runs day trading only, from GitHub, with its own keys | Accepted | `2fb9bf5` |
| 7 | 2026-12-03 | Daily and swing skip symbols the day trader traded that day | Accepted | `73d2bb9` |
| 6 | 2026-12-03 | Server loads new code only in quiet hours | Accepted | `fea5cc7` |
| 5 | 2026-12-03 | Pause stops new entries in both programs, never exits | Accepted | `4850fe4` |
| 4 | 2026-12 | No leverage, no shorting on paper account 1 only: `bot.py` sets it to 1x margin. Account 2 (`BOT_PROFILE=day2`) is not configured by the bot; it uses up to 2x intraday and is flat by the close | Accepted | `settings.NO_LEVERAGE`, `bot.py` main, `settings.py` day2 profile |
| 3 | 2026-12 | Each strategy owns its own symbols, except daily and swing which share a list and are tracked in `OWNED` | Accepted | `bot.py` header |
| 2 | 2026-12 | Order POSTs are never retried on network errors | Accepted | `alpaca_api._req` |
| 1 | 2026-12 | Raw market data stays out of the repo; only results are committed | Accepted | `backtest/data.py` |

## Proposed by the 2026-12-06 audit (need Joan's approval one by one)

* One order layer and risk gate that every order passes, with deterministic client ids and lookup after timeouts.
* Pause stored where both programs read it with credentials, failing closed for new entries.
* A lease so only one program per role can trade an account.
* A data only key for research workflows; results pushed to a results branch.
* Server deploys from a tag that Joan moves, not from `main`.
* The 5 minute loop moves to the Oracle server if the repo goes private.
