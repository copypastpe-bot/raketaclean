#!/usr/bin/env bash
# Общий ключ рабочего бота и робота crm-agent: «где клиент писал последним» (Р-41, Р-42).
# Запускает владелец (ключи ведёт он) со своего мака:  bash scripts/lookup_key.sh
# Ключ случайный, сразу дописывается в .env обоих серверов, на экран не выводится.
# Ключ уже есть хотя бы на одном сервере — ничего не меняет.
set -euo pipefail

ROBOT=(contabo /home/deploy/crm-agent/.env WAHELP_LOOKUP_KEY)
BOT=(timeweb /opt/telegram-bot/.env CRM_AGENT_LOOKUP_KEY)

run() { ssh -o ConnectTimeout=15 "$1" "$2"; }

check() {
    run "$1" "test -w $2 || { echo '$1: нет доступа к $2'; exit 1; }
              ! grep -q '^$3=' $2 || { echo '$1: $3 уже есть — ничего не меняю'; exit 1; }
              test -z \"\$(tail -c1 $2)\" || { echo '$1: $2 не кончается переводом строки'; exit 1; }" < /dev/null
}

put() {
    printf '%s=%s\n' "$3" "$K" | run "$1" "cat >> $2; echo \"$1: $3 на месте: \$(grep -c '^$3=[0-9a-f]\{64\}\$' $2)\""
}

check "${ROBOT[@]}"
check "${BOT[@]}"
K=$(openssl rand -hex 32)
put "${ROBOT[@]}"
put "${BOT[@]}"
