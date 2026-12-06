# Rules for AI agents working on this repo

Owner: Joan. Both Alpaca accounts are paper. This repo is independent of the Kalshi bot; never mix code, keys, servers or data.

## Before changing anything

* Read `docs/ARCHITECTURE.md` and `docs/DECISIONS.md`. Do not reverse an accepted decision without Joan's approval.
* Explain the intended change to Joan before any substantial edit. Small, separate PRs; one concern each.
* Never change live behaviour, rules, money shares (`settings.ALLOC`), credentials, the pause, or the Oracle server without Joan's approval of that specific change. `settings.py` is frozen until the Dec 16 2026 review except for bug fixes.
* Never print or commit secrets. Research and lab work must not use or request production credentials.

## Working

* Work on a `claude/...` branch, never directly on `main`. `main` is deployed to the server automatically.
* Record which agent works on which branch in the PR description; avoid editing files another open PR changes.
* Run `python -m pytest -q tests` before asking for review; add a regression test for every bug fixed.
* Keep `data/` out of code PRs: the bot commits it every 5 minutes.
* Update `docs/ARCHITECTURE.md` and add a `docs/DECISIONS.md` entry when a design decision changes.
