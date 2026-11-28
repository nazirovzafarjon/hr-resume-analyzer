#!/bin/sh
# Entry point of the `alertmanager` service (docker-compose.prod.yml).
#
# Alertmanager does not read environment variables in its configuration, so
# it is written here at start from .env:
#   ALERT_TELEGRAM_BOT_TOKEN  (defaults to TELEGRAM_BOT_TOKEN, the app's bot)
#   ALERT_TELEGRAM_CHAT_ID    the chat that receives alerts (a number; a group
#                             id starts with -100)
# Without both, alerts are kept in Alertmanager only and a warning is
# logged at every start. The token goes to a file readable by this process
# only, never into the configuration file or the logs.
set -eu

out=/tmp/alertmanager
mkdir -p "$out"
umask 077

token=${ALERT_TELEGRAM_BOT_TOKEN:-}
chat=${ALERT_TELEGRAM_CHAT_ID:-}

if [ -n "$token" ] && [ -n "$chat" ]; then
    case "$chat" in
        -[0-9]* | [0-9]*) ;;
        *) echo "[ERROR] ALERT_TELEGRAM_CHAT_ID must be a number, got '$chat'" >&2; exit 1 ;;
    esac
    case "${chat#-}" in *[!0-9]*) echo "[ERROR] ALERT_TELEGRAM_CHAT_ID must be a number" >&2; exit 1 ;; esac
    printf '%s' "$token" > "$out/bot_token"
    receiver=$(cat <<EOF
    telegram_configs:
      - bot_token_file: $out/bot_token
        chat_id: $chat
        parse_mode: HTML
        send_resolved: true
EOF
)
    echo "alerts go to Telegram chat $chat"
else
    receiver=""
    echo "[WARNING] ALERT_TELEGRAM_BOT_TOKEN/TELEGRAM_BOT_TOKEN and ALERT_TELEGRAM_CHAT_ID are not both set:" \
         "alerts are kept in Alertmanager and nobody is notified." >&2
fi

cat > "$out/alertmanager.yml" <<EOF
# Written by monitoring/alertmanager/entrypoint.sh at start; do not edit.
route:
  receiver: operators
  group_by: [alertname]
  group_wait: 30s
  group_interval: 5m
  # A firing alert is repeated every 4 hours until it resolves.
  repeat_interval: 4h

# A critical alert silences the warnings of the same instance while it fires.
inhibit_rules:
  - source_matchers: [severity="critical"]
    target_matchers: [severity="warning"]
    equal: [instance]

receivers:
  - name: operators
$receiver
EOF

amtool check-config "$out/alertmanager.yml" >/dev/null
exec /bin/alertmanager --config.file="$out/alertmanager.yml" --storage.path=/alertmanager "$@"
