#!/bin/bash

APP_DIR="/home/sun/strategist-council"
PORT=5300
LOG_FILE="/tmp/strategist-council.log"

is_running() {
  /usr/bin/python3 - <<PY
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    raise SystemExit(0 if s.connect_ex(('127.0.0.1', $PORT)) == 0 else 1)
finally:
    s.close()
PY
}

stop_existing() {
  pkill -f "/usr/bin/python3 app.py --port $PORT" >/dev/null 2>&1 || true
  pkill -f "python3 app.py --port $PORT" >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    is_running || return 0
    sleep 0.3
  done
}

stop_existing
cd "$APP_DIR" || exit 1
setsid /usr/bin/python3 app.py --port "$PORT" >> "$LOG_FILE" 2>&1 < /dev/null &
for _ in 1 2 3 4 5 6 7 8 9 10; do
  is_running && break
  sleep 0.5
done

xdg-open "http://127.0.0.1:$PORT" >/dev/null 2>&1 &
