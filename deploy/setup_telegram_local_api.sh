#!/usr/bin/env bash
# Cài Telegram Local Bot API Server trên VPS để bot tải được video > 20 MB (tới 2 GB).
# Chạy bằng root, lặp lại được:
#   TELEGRAM_API_ID=123456 TELEGRAM_API_HASH=abcdef... sudo -E bash deploy/setup_telegram_local_api.sh
# Hoặc truyền qua stdin (dòng 1: api_id, dòng 2: api_hash) để không lộ trong env/argv:
#   printf '%s\n%s\n' "$API_ID" "$API_HASH" | sudo bash deploy/setup_telegram_local_api.sh --stdin
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/tokmatrix}"
APP_USER="${APP_USER:-tokmatrix}"
PY="$APP_DIR/venv/bin/python"
STORAGE_DIR="${TG_LOCAL_STORAGE_DIR:-/var/lib/tokmatrix-tg-bot-api}"
CONTAINER_NAME="tokmatrix-tg-bot-api"
PORT="${TG_LOCAL_API_PORT:-8081}"
IMAGE="${TG_LOCAL_API_IMAGE:-aiogram/telegram-bot-api:latest}"
DROPIN_DIR="/etc/systemd/system/tokmatrix-web.service.d"
DROPIN_FILE="$DROPIN_DIR/telegram-local-api.conf"

USE_STDIN=0
while [ $# -gt 0 ]; do
    case "$1" in
        --stdin) USE_STDIN=1 ;;
        *) echo "Tham số lạ: $1" >&2; exit 2 ;;
    esac
    shift
done

[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng root (sudo)." >&2; exit 1; }

if ! command -v docker >/dev/null 2>&1; then
    echo "Chưa có Docker. Cài Docker trước (vd: curl -fsSL https://get.docker.com | sh) rồi chạy lại." >&2
    exit 1
fi

if [ "$USE_STDIN" = 1 ]; then
    IFS= read -r TELEGRAM_API_ID || true
    IFS= read -r TELEGRAM_API_HASH || true
fi

if [ -z "${TELEGRAM_API_ID:-}" ] && [ -t 0 ]; then
    read -r -p "TELEGRAM_API_ID (lấy tại https://my.telegram.org): " TELEGRAM_API_ID
fi
if [ -z "${TELEGRAM_API_HASH:-}" ] && [ -t 0 ]; then
    read -r -s -p "TELEGRAM_API_HASH: " TELEGRAM_API_HASH
    echo
fi

if [ -z "${TELEGRAM_API_ID:-}" ] || [ -z "${TELEGRAM_API_HASH:-}" ]; then
    echo "Thiếu TELEGRAM_API_ID hoặc TELEGRAM_API_HASH." >&2
    exit 1
fi

BOT_TOKEN="$(cd "$APP_DIR" && runuser -u "$APP_USER" -- "$PY" -c 'from bkt_web import key_vault; print(key_vault.get_key("notify.telegram"))')"
if [ -z "$BOT_TOKEN" ]; then
    echo "Chưa có token bot trong key vault (notify.telegram). Chạy deploy/setup_telegram_notify.sh --token-stdin trước." >&2
    exit 1
fi

APP_UID="$(id -u "$APP_USER")"
APP_GID="$(id -g "$APP_USER")"

mkdir -p "$STORAGE_DIR" "$STORAGE_DIR/tmp"
chown -R "${APP_UID}:${APP_GID}" "$STORAGE_DIR"
chmod 750 "$STORAGE_DIR"

# Dừng bot polling trước khi logOut khỏi cloud api.telegram.org để tránh xung đột getUpdates
systemctl stop tokmatrix-web.service >/dev/null 2>&1 || true

# logOut khỏi cloud api.telegram.org trước khi chuyển sang local (bỏ qua nếu đã logOut trước đó)
curl -sf "https://api.telegram.org/bot${BOT_TOKEN}/logOut" >/dev/null 2>&1 || true

docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d \
    --name "$CONTAINER_NAME" \
    --restart unless-stopped \
    --user "${APP_UID}:${APP_GID}" \
    --entrypoint telegram-bot-api \
    -p "127.0.0.1:${PORT}:8081" \
    -v "${STORAGE_DIR}:${STORAGE_DIR}" \
    -e "TELEGRAM_API_ID=${TELEGRAM_API_ID}" \
    -e "TELEGRAM_API_HASH=${TELEGRAM_API_HASH}" \
    "$IMAGE" \
    --local \
    --http-port=8081 \
    --dir="$STORAGE_DIR" \
    --temp-dir="$STORAGE_DIR/tmp" >/dev/null

mkdir -p "$DROPIN_DIR"
cat > "$DROPIN_FILE" <<EOF
[Service]
Environment="TOKMATRIX_TELEGRAM_API=http://127.0.0.1:${PORT}"
EOF

systemctl daemon-reload
systemctl start tokmatrix-web.service

for _ in $(seq 1 20); do
    RESP="$(curl -s "http://127.0.0.1:${PORT}/bot${BOT_TOKEN}/getMe" || true)"
    if printf '%s' "$RESP" | grep -q '"ok":true'; then
        echo "Xong. Telegram Local Bot API đang chạy tại http://127.0.0.1:${PORT} (hỗ trợ file tới 2 GB)."
        exit 0
    fi
    sleep 1
done

echo "Cảnh báo: container $CONTAINER_NAME chưa trả ok:true cho getMe trên 127.0.0.1:${PORT}. Kiểm tra: docker logs $CONTAINER_NAME" >&2
exit 1
