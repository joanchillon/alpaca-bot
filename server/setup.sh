#!/bin/bash
# One-time setup of the day trading server (Ubuntu). Run with:
#   sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/joanchillon/alpaca-bot/main/server/setup.sh)"
set -e
echo "Alpaca day trading server setup"
read -r -p "Alpaca paper Key ID: " KEY_ID
read -r -s -p "Alpaca paper Secret Key (hidden while you paste): " SECRET
echo
if [ -z "$KEY_ID" ] || [ -z "$SECRET" ]; then echo "Both keys are needed. Nothing changed."; exit 1; fi

apt-get update -qq && apt-get install -y -qq git python3-venv >/dev/null
id bot >/dev/null 2>&1 || useradd -m bot
printf 'ALPACA_KEY_ID=%s\nALPACA_SECRET_KEY=%s\n' "$KEY_ID" "$SECRET" > /home/bot/alpaca.env
chmod 600 /home/bot/alpaca.env && chown bot:bot /home/bot/alpaca.env
[ -d /home/bot/alpaca-bot/.git ] || sudo -u bot git clone -q https://github.com/joanchillon/alpaca-bot.git /home/bot/alpaca-bot
[ -d /home/bot/venv ] || sudo -u bot python3 -m venv /home/bot/venv

cat > /etc/systemd/system/alpaca-day.service <<'EOF'
[Unit]
Description=Alpaca day trading bot
After=network-online.target
Wants=network-online.target
[Service]
User=bot
WorkingDirectory=/home/bot/alpaca-bot
EnvironmentFile=/home/bot/alpaca.env
ExecStart=/bin/bash -c 'git pull -q; /home/bot/venv/bin/pip install -q -r server/requirements.txt; exec /home/bot/venv/bin/python server/main.py'
Restart=always
RestartSec=60
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable alpaca-day >/dev/null 2>&1
systemctl restart alpaca-day
sleep 20

# check the keys work
if curl -fsS -o /dev/null -H "APCA-API-KEY-ID: $KEY_ID" -H "APCA-API-SECRET-KEY: $SECRET" https://paper-api.alpaca.markets/v2/account; then
  echo "Keys work."
else
  echo "Alpaca rejected the keys. Run this setup again with the paper keys."
fi
systemctl --no-pager --lines=5 status alpaca-day | head -12
echo "Done. The bot now runs on its own, restarts by itself and updates itself from GitHub."
