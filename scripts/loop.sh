#!/usr/bin/env bash
# Runs the bot every 5 minutes for LOOP_MINUTES, then starts a fresh GitHub run of itself.
# GitHub's own schedule skips most runs, so the loop keeps the bot on time.
set -u
end=$((SECONDS + ${LOOP_MINUTES:-345} * 60))
git config user.name "alpaca-bot"
git config user.email "alpaca-bot@users.noreply.github.com"

alert() {   # $1 title, $2 file, $3 comment on an open issue (yes/no)
  n=$(gh issue list --repo "$GITHUB_REPOSITORY" --state open --search "in:title $1" --json number --jq '.[0].number // empty')
  if [ -n "$n" ]; then
    [ "$3" = "yes" ] && gh issue comment "$n" --repo "$GITHUB_REPOSITORY" --body-file "$2"
  else
    { cat "$2"; echo; echo "Close this issue once it is handled."; echo "@$GITHUB_REPOSITORY_OWNER"; } > /tmp/body.md
    gh issue create --repo "$GITHUB_REPOSITORY" --title "$1" --body-file /tmp/body.md
  fi
}

while :; do
  start=$SECONDS
  git pull -q --rebase || git rebase --abort 2>/dev/null
  rm -f /tmp/bot_alert.md /tmp/bot_health.md
  if ! timeout 280 python bot.py; then
    [ -f /tmp/bot_alert.md ] || echo "The bot run failed. Open the Actions tab for details." > /tmp/bot_alert.md
  fi
  [ -f /tmp/bot_health.md ] && alert "Alpaca strategy check" /tmp/bot_health.md yes
  [ -f /tmp/bot_alert.md ] && alert "Alpaca bot alert" /tmp/bot_alert.md no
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
