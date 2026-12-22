#!/usr/bin/env bash
# Runs the bot every 5 minutes for LOOP_MINUTES, then starts a fresh GitHub run of itself.
# GitHub's own schedule skips most runs, so the loop keeps the bot on time.
# Alerts: only critical problems mention the repo owner (GitHub emails Joan only for mentions); the others open or
# update an issue without a mention.
set -u
end=$((SECONDS + ${LOOP_MINUTES:-345} * 60))
fails=0
last_slip=-3600
git config user.name "alpaca-bot"
git config user.email "alpaca-bot@users.noreply.github.com"

alert() {   # $1 title, $2 file, $3 comment on an open issue (yes/no), $4 mention the owner (yes/no)
  local body=/tmp/alert_body.md
  { cat "$2"; [ "$4" = "yes" ] && { echo; echo "@$GITHUB_REPOSITORY_OWNER"; }; } > "$body"
  # Only an open issue the bot itself opened, with exactly this title: an issue someone else opens never silences alerts.
  n=$(gh issue list --repo "$GITHUB_REPOSITORY" --state open --author "app/github-actions" --search "in:title $1" \
        --json number,title --jq '.[] | "\(.number)\t\(.title)"' | awk -F'\t' -v t="$1" '$2 == t { print $1; exit }')
  if [ -n "$n" ]; then
    [ "$3" = "yes" ] && gh issue comment "$n" --repo "$GITHUB_REPOSITORY" --body-file "$body"
  else
    { echo; echo "Close this issue once it is handled."; } >> "$body"
    gh issue create --repo "$GITHUB_REPOSITORY" --title "$1" --body-file "$body"
  fi
}

hc_ping() {   # outside watchdog: healthchecks.io emails Joan if no good run arrives in time (also if this loop dies)
  [ -n "${HC_PING_URL:-}" ] || return 0   # not set up yet: nothing to do
  curl -fsS -m 10 --retry 3 -o /dev/null "$HC_PING_URL" || echo "watchdog ping failed (the run itself is fine)"
}

while :; do
  start=$SECONDS
  git pull -q --rebase || git rebase --abort 2>/dev/null
  rm -f /tmp/bot_alert.md /tmp/bot_health.md /tmp/bot_critical.md
  if timeout 280 python bot.py; then
    fails=0
    hc_ping
  else
    fails=$((fails + 1))
    [ -f /tmp/bot_alert.md ] || echo "The bot run failed. Open the Actions tab for details." > /tmp/bot_alert.md
    [ $fails -eq 3 ] && echo "* The bot has failed 3 runs in a row (15 minutes): it is not trading. Open the Actions tab." >> /tmp/bot_critical.md
  fi
  [ -f /tmp/bot_critical.md ] && alert "Alpaca CRITICAL" /tmp/bot_critical.md yes yes
  [ -f /tmp/bot_health.md ] && alert "Alpaca strategy check" /tmp/bot_health.md yes no
  [ -f /tmp/bot_alert.md ] && alert "Alpaca bot alert" /tmp/bot_alert.md no no
  # Execution cost report (A 2.1s, read only): once an hour, after the alerts (they never wait for it) and before
  # git add so it goes in this beat's commit; its own process with its own timeout, and only when this beat left
  # time for it, so it never delays the next bot run. A failure never fails the loop.
  if [ $((SECONDS - last_slip)) -ge 3600 ] && [ $((SECONDS - start)) -lt 150 ]; then
    last_slip=$SECONDS
    timeout 120 python scripts/slippage.py data --budget 90 || echo "slippage report failed (the bot run itself is fine)"
  fi
  git add data/
  if ! git diff --cached --quiet; then
    git commit -q -m "bot run $(date -u +%Y-%m-%dT%H:%MZ)"
    for i in 1 2 3; do git pull -q --rebase && git push -q && break; sleep 5; done
  fi
  [ $SECONDS -ge $end ] && break
  wait=$((300 - (SECONDS - start)))
  [ $wait -gt 0 ] && sleep $wait
done
gh workflow run bot.yml --repo "$GITHUB_REPOSITORY" --ref main
