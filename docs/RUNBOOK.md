# Runbook

What to do when something breaks. Both accounts are **paper**. Written from the code at `be12574` (2026-12-06); the Oracle host itself was not inspected. Steps marked **Joan** need Joan himself (credentials, Oracle, approvals). Never paste key values into issues, PRs, chats or files.

## Where things run

| Part | Runs on | How to see it is alive |
|---|---|---|
| Account 1 loop (`bot.py`) | GitHub Actions `bot.yml`, one run loops every 5 min for ~6 h then starts the next | a `bot run <time>` commit on `main` every 5 min |
| Account 1 server (`server/main.py`) | Oracle VM, systemd `alpaca-day`, user `bot` | heartbeat: the account 1 watchlist named `server <UTC time> v<version>`; a "server silent" issue if it stops (checked only while the market is open) |
| Account 2 loop (`server/main.py`, `BOT_PROFILE=day2`) | GitHub Actions `day2.yml` | an `in_progress` run of "Day trading account" in the Actions tab |
| Alerts | GitHub issues opened by `scripts/loop.sh`; only "Alpaca CRITICAL" mentions Joan, so only it is emailed (his GitHub account emails mentions only) | "Alpaca CRITICAL" (server silent, bot failed 3 runs in a row, keys refused, `state.json` unreadable, entries sent while paused, lease or second copy), "Alpaca bot alert", "Alpaca strategy check" |
| Outside watchdog | healthchecks.io check, pinged by `scripts/loop.sh` after each good run (secret `ALPACA_HC_PING_URL`; empty = off) | healthchecks.io emails Joan when no good run arrives within 5 min + 15 min grace: the account 1 loop died, or every run fails |

## 1. Pause and resume

* **Pause:** Actions → "Pause switch" (`pause.yml`) → Run workflow → `pause`. It commits `data/PAUSE_STATE` = `paused` to `main` (and `data/PAUSED.flag`, kept during the move from the old switch).
  * The rule everywhere: **only an exact `running` in `data/PAUSE_STATE` lets new entries happen**. Missing, empty, anything else = paused. Exits are never blocked.
  * Account 1 loop: reads the file after its `git pull`, from the next run (≤5 min).
  * Account 1 server and account 2 (`day2.yml`): `server/switch.py` reads the file from GitHub with `git fetch` every 5 min. If it cannot read it for over 15 min (GitHub down, network, repo access), **new entries stop by themselves**; exits go on. The log shows `[pause] PAUSED: ...` with the reason.
* **Resume:** same workflow → `resume` (writes `running`). If the programs stay paused after a resume, check that `data/PAUSE_STATE` on `main` says exactly `running`, and that the server can `git fetch` (its log).
* **Stop everything at once (Joan):** disable the workflows `bot.yml` and `day2.yml` in the Actions tab, cancel their running runs, and on Oracle `sudo systemctl stop alpaca-day`. Open orders stay at Alpaca: cancel them on the Alpaca paper dashboard if needed.

## 2. The account 1 loop stopped (no `bot run` commit for 15 min)

1. Actions → "Alpaca bot": is a run `in_progress`? If one failed, open its log.
2. If none is running: the schedule (`:07`, `:37`) may restart it, but GitHub often skips scheduled runs; if no run has started within 30 min, Run workflow on `bot.yml` (`main`) by hand.
3. If a run fails at once with a Python error: look at the last commit to `main`. A bad code push is fixed with `git revert` of that commit (PR), right after a `bot run` commit.
4. If the alert says `data/state.json is unreadable`: see section 4. Until it is restored the account 1 loop does nothing, **exits included** (positions stay open); the Oracle server and account 2 keep running.

## 3. Account 2 loop stopped

The schedule (`:17`) may restart it, but GitHub often skips scheduled runs; if not, Actions → "Day trading account" → Run workflow (`main`) by hand. It keeps no files in the repo; it rebuilds from the broker on start.

Account 2's fills and daily equity: the artifact `day2-export-…` of each `day2.yml` run (and of `day2_check.yml`, run by hand), made by `scripts/day2_export.py` (read only).

## 4. Restore data (`data/` in the repo)

The repo history is the backup: every `bot run` commits `data/`.

* **Corrupt `state.json` or a CSV** (half written after a kill): restore the last good copy from git, in a PR or a commit right after a `bot run`:
  ```
  git log --oneline -5 -- data/state.json
  git checkout <last good commit> -- data/state.json
  ```
  Then check that the next `bot run` works. `last_fill_time` in `state.json` decides which fills are read again: fills already in `fills.csv` are skipped by their `fill_id`, so an older copy does not duplicate them (A 1.1). Rows written before A 1.1 have no `fill_id`; `scripts/find_duplicate_fills.py` lists their duplicates (read only, needs the account 1 keys).
* **Raw files are never edited by hand** (`fills.csv`, `orders.csv`, `equity.csv`). Corrections go in a derived file with its own name.
* The server keeps no files: a restart rebuilds from Alpaca.

## 5. Rebuild the Oracle server (Joan)

1. Create an Ubuntu VM in Oracle (any small shape; the server needs Python 3 and outbound HTTPS).
2. Run as root and type the **account 1 paper** keys at the hidden prompts:
   ```
   sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/joanchillon/alpaca-bot/main/server/setup.sh)"
   ```
   It creates user `bot`, `/home/bot/alpaca.env` (mode 600), clones the repo, installs `alpaca-day.service` and checks the keys.
3. Check: `systemctl status alpaca-day` shows `active (running)`, and a new heartbeat appears in the watchlist within 10 min.
4. Make sure the old VM is stopped. Two servers on the same account would both trade: the lease (A 2.3) only reports it for now (log mode), it does not stop it yet.
5. Lease: the new server makes its installation id at its first start and shows it in the heartbeat as `@<8 hex>.<process>`. With Joan's yes, run the **Lease** workflow (`lease.yml`): role `server-main`, holder = those 8 characters. Until then `data/LEASE` says `pending` and nothing is reported.

How the server updates itself: it `git pull`s on every start, restarts to load new code only in quiet hours (weekends, before 07:50 or after 16:10 New York) and restarts every night at 02:00 New York.

### Two copies (heartbeat `D!` or `L!`, issue `dup-server-*` or `lease-other-*`)

Log mode: nothing was blocked, both copies may still be trading.
1. Look at the heartbeat and `data/LEASE`: which installation holds the lease, and which is the other.
2. Joan stops the copy that is not the holder: `systemctl stop alpaca-day` on that VM, or stops that VM or the test process.
3. Check in Alpaca that there are no duplicate open orders; cancel the extra one by hand if there is.
4. `D!` stays in the heartbeat until the server restarts (nightly at 02:00 New York).
If the installation id file is deleted the server makes a new one and shows `L!` until the lease is moved.

## 6. Rotate keys (Joan)

Alpaca paper dashboard → regenerate the keys of that account, then:

| Account | Update | Effect until updated |
|---|---|---|
| 1 | GitHub secrets `ALPACA_KEY_ID`, `ALPACA_SECRET_KEY` **and** run `setup.sh` again on Oracle (section 5, step 2) | account 1 loop and server fail; the server stays down until `setup.sh` runs |
| 2 | GitHub secrets `ALPACA2_KEY_ID`, `ALPACA2_SECRET_KEY` | account 2 loop fails |

After rotating: Run workflow on the affected loop and check the next `bot run` commit / heartbeat. The research workflows (`lab.yml`, `backtest.yml`) use only the data only account's keys (`ALPACA_DATA_KEY_ID`, `ALPACA_DATA_SECRET_KEY`, A 3.1), so rotating the trading keys does not touch them; `tests/test_research_keys.py` fails if they ever read another secret.

## 7. Things that look broken but are not

* There is no quiet `bot run`: equity is written every run, so a gap of over 15 min between `bot run` commits means the loop stopped.
* A fill recorded one run late: closes are recorded on the next run by design.
* `LIVE` must stay `false` (repo variable). If it shows anything else, pause and tell Joan.
* A health issue "risk gate … logged N order(s)" or ` RB<n>` in the server heartbeat: the risk gate is in log mode (A 2.1b), nothing was stopped. Account 1: the rows are in `logs/risk_log_server.csv` on the Oracle server (Joan), the daily count in `data/server_risk_blocks.csv`. Account 2: the run's artifact `risk-log-server-…` in `day2.yml`.

## Restore drill

Done on 2026-12-06 in a scratch clone, never on `main`: see the PR that added this file for the steps and result.
