#!/usr/bin/env bash
# Second paper account (day trading only, BOT_PROFILE=day2): runs the server program for up to ~5h45m,
# handing over to a fresh GitHub run at a calm moment (12:10 to 12:25 New York) when possible.
set -u
start=$SECONDS
while :; do
  git pull -q --rebase || true
  python server/main.py &
  pid=$!
  while kill -0 $pid 2>/dev/null; do
    sleep 30
    el=$(( (SECONDS - start) / 60 ))
    hm=$(TZ=America/New_York date +%H%M)
    if [ $el -ge 345 ] || { [ $el -ge 200 ] && [ "$hm" -ge 1210 ] && [ "$hm" -le 1225 ]; }; then
      kill $pid; wait $pid 2>/dev/null
      gh workflow run day2.yml --repo "$GITHUB_REPOSITORY" --ref main
      exit 0
    fi
  done
  sleep 10                                     # the program exited (new code or nightly restart): start again
done
