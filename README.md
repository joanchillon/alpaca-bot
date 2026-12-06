# alpaca-bot

Trading bot for two Alpaca **paper** accounts. Owner: Joan. Independent of the Kalshi bot.

* What runs where, the order path and the invariants: `docs/ARCHITECTURE.md`.
* Design decisions: `docs/DECISIONS.md`.
* Rules for AI agents: `AGENTS.md`.
* Rules and money shares: `settings.py` (frozen until the Dec 16 2026 review).
* Tests: `python -m pytest -q tests`.
* Pause: run the `pause.yml` workflow (writes `data/PAUSED.flag`; stops new entries, never exits).

* When something breaks (pause, restart, restore data, rebuild the server, rotate keys): `docs/RUNBOOK.md`.
